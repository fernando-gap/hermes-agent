"""Regression for #138992: dispatched cards retain headless approval semantics."""
import asyncio
from contextlib import closing
from types import SimpleNamespace

import pytest
from tests.fixtures.storage_read import transcript_rows


def test_kanban_submission_enters_single_query_approval_context(tmp_path, monkeypatch):
    from gateway.session_contract import AdmissionReceipt, SessionActor, SessionRef
    from gateway.session_finite import execute_finite_admission, finite_turn_required, unattended_turn
    from gateway.session_kanban import run_task
    from hermes_cli import kanban_db as kb
    from hermes_cli.kanban_db_connect import connect
    from persistence_assembly import profile_scope
    from approval.context import _is_single_query_approval_context

    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    monkeypatch.setenv('HERMES_KANBAN_HOME', str(tmp_path))
    for name in ('HERMES_KANBAN_DB', 'HERMES_DELEGATED_CHILD', 'HERMES_SINGLE_QUERY_SESSION'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr('hermes_cli.profiles.resolve_profile_env', lambda name: str(tmp_path))
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    kb.create_board('owned')
    with closing(connect(board='owned')) as conn:
        task_id = kb.create_task(conn, title='Headless work', assignee='default',
                                workspace_kind='dir', workspace_path=str(workspace))
        kb.recompute_ready(conn)
        task = kb.claim_task(conn, task_id)
    config = {'model': {'default': 'loop-model', 'provider': 'custom'},
              'platform_toolsets': {'cli': ['terminal']}}
    monkeypatch.setattr('gateway.run._load_gateway_config', lambda: config)
    ref = SessionRef(str(tmp_path), 'owner-session')
    policies = []

    def create(authority, actor, params, *, trusted_policy, trusted_secrets):
        policies.append(trusted_policy)
        return ref

    monkeypatch.setattr('gateway.session_local.create_local_session', create)
    observed = []

    async def execute(authority, ref, row):
        observed.append((_is_single_query_approval_context(), finite_turn_required(), unattended_turn()))

    monkeypatch.setattr('gateway.session_ingress.execute_admission', execute)

    async def submit(actor, submission, **kwargs):
        await execute_finite_admission(authority, ref, {'admission_id': 'admission', 'payload': submission.payload})
        return AdmissionReceipt('admission', ref, 1, 'queued', None, 1, None)

    async def resume(ref, params):
        pass

    authority = SimpleNamespace(profile_id=str(tmp_path), submit=submit,
                                persistence=SimpleNamespace(scope=profile_scope(home=tmp_path),
                                                            sessions=SimpleNamespace(get=lambda sid: None)))
    actor = SessionActor('owner', str(tmp_path), frozenset({'session:create'}), 'transport')
    connection = SimpleNamespace(authority=authority, actor=actor, native_owner=True, resume=resume)
    params = dict(board='owned', task_id=task.id, run_id=task.current_run_id, claim_lock=task.claim_lock)
    result = asyncio.run(run_task(connection, params))
    assert result['session_id'] == ref.session_id
    assert policies[0].source == 'kanban'
    assert observed == [(True, True, False)], 'card turns must be finite without granting unattended auto-approval'
    assert finite_turn_required() is None


@pytest.fixture
def kanban_owner(tmp_path, monkeypatch):
    """A real owner authority and a claimed card on its board; call it with the profile config."""
    import json
    from gateway import run
    from gateway.session_controls import AuthorityConnection
    from hermes_cli import kanban_db as kb
    from hermes_cli.kanban_db_connect import connect
    from tests.gateway.test_session_follow_profile_config import _owner

    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    monkeypatch.setenv('HERMES_KANBAN_HOME', str(tmp_path))
    for name in ('HERMES_KANBAN_DB', 'HERMES_DELEGATED_CHILD', 'HERMES_SINGLE_QUERY_SESSION', 'HERMES_YOLO_MODE'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(run, '_hermes_home', tmp_path)
    monkeypatch.setattr('hermes_cli.profiles.resolve_profile_env', lambda name: str(tmp_path))

    def build(config):
        (tmp_path / 'config.yaml').write_text(json.dumps(config))
        kb.create_board('owned')
        with closing(connect(board='owned')) as conn:
            task_id = kb.create_task(conn, title='Headless work', assignee='default',
                                    workspace_kind='dir', workspace_path=str(tmp_path))
            kb.recompute_ready(conn)
            task = kb.claim_task(conn, task_id)
        store, runner, authority, dashboard = _owner(tmp_path)
        authority.profile_id = str(tmp_path)
        monkeypatch.setattr(authority, '_schedule', lambda ref: None)
        connection = AuthorityConnection(authority, object(), {
            'user_id': 'owner', 'provider': 'local', 'profile_id': authority.profile_id,
            'instance_id': authority.instance_id, 'native_bootstrap': True,
            'capabilities': ['session:create', 'session:read', 'session:submit', 'session:control']})

        async def close():
            await connection.close()
            await dashboard.close()
            store.close_all_db_handles()

        params = dict(board='owned', task_id=task.id, run_id=task.current_run_id, claim_lock=task.claim_lock)
        return SimpleNamespace(runner=runner, authority=authority, connection=connection, params=params, close=close)
    return build


_CONFIG = {'model': {'default': 'loop-model', 'provider': 'custom'}, 'platform_toolsets': {'cli': ['terminal']}}


@pytest.mark.parametrize('mode', ['deny', 'approve'])
def test_durable_kanban_admission_preserves_headless_policy_in_worker(kanban_owner, mode):
    from gateway.session_authority import admission_row
    from gateway.session_contract import SessionRef
    from gateway.session_kanban import run_task
    from gateway.session_managed_worker import _bootstrap, worker_turn_scope
    from gateway.session_policy import policy_for_source
    from approval.gate import request_tool_approval
    from approval.context import _is_single_query_approval_context

    owner = kanban_owner({**_CONFIG, 'approvals': {'mode': 'smart', 'single_query_mode': mode}})
    authority = owner.authority

    async def scenario():
        try:
            first = await run_task(owner.connection, owner.params)
            retry = await run_task(owner.connection, owner.params)
            assert retry == first
            sid = first['session_id']
            rows = authority.persistence.admissions.list(session_id=sid)
            assert len(rows) == 1
            policy = policy_for_source(owner.runner, authority.sessions[sid].source)
            assert policy.source == 'kanban'
            frame = _bootstrap(authority, SessionRef(authority.profile_id, sid), admission_row(rows[0]), policy,
                               {'execution_id': 'probe', 'session_id': sid})
            with worker_turn_scope(frame):
                assert _is_single_query_approval_context(), 'persisted card must reach worker as single-query'
                result = request_tool_approval('execute_code', 'headless test',
                    approval_callback=lambda *args: (_ for _ in ()).throw(AssertionError('must not prompt')))
                assert result['approved'] is (mode == 'approve')
                if mode == 'deny':
                    assert 'single' in result['message'].lower()
        finally:
            await owner.close()

    asyncio.run(scenario())


def test_retry_of_pre_finite_kanban_admission_returns_original_receipt(kanban_owner, monkeypatch):
    """An attempt admitted before cards were finite keeps its committed payload on retry: the
    upgraded run_task must return the original receipt, not admission_conflict. The retry reads
    that payload by its exact admission key, never by listing the session's admissions."""
    from gateway.session_kanban import run_task

    owner = kanban_owner(_CONFIG)
    authority = owner.authority
    real_submit = authority.submit
    admissions = authority.persistence.admissions
    list_admissions = admissions.list

    async def pre_finite_submit(actor, submission, **kwargs):
        # The payload run_task committed before this change: no finite flag (and no card marker).
        payload = {k: v for k, v in submission.payload.items() if k != 'finite'}
        return await real_submit(actor, type(submission)(submission.request_id, submission.ref, payload, submission.intent))

    def no_listing(*args, pending_only=True, **kwargs):
        if not pending_only:  # the whole-session listing a scan for the retried row reads
            raise AssertionError('retry must use the exact-key admission lookup')
        return list_admissions(*args, pending_only=pending_only, **kwargs)

    async def scenario():
        try:
            monkeypatch.setattr(authority, 'submit', pre_finite_submit)
            first = await run_task(owner.connection, owner.params)
            monkeypatch.setattr(authority, 'submit', real_submit)
            monkeypatch.setattr(admissions, 'list', no_listing)
            retry = await run_task(owner.connection, owner.params)
            assert retry == first
            rows = list_admissions(session_id=first['session_id'], pending_only=False)
            assert len(rows) == 1 and 'finite' not in rows[0].payload
        finally:
            await owner.close()

    asyncio.run(scenario())


def _lose_across_restart(authority, sid):
    """Claim the card's admission under this owner, then a new owner epoch boots on the same store
    and runs the real boot recovery (fence ``unknown``, then settle the unattended ones)."""
    from gateway.session_persistence import authority_persistence
    from gateway.session_unattended_unknown import settle_recovered_unattended
    store = authority.persistence
    claimed = store.admissions.claim(epoch=authority.epoch, session_id=sid)
    assert claimed and claimed.status == 'started'
    epoch = store.runtime.begin_epoch(instance_id='owner-2')
    assert store.admissions.recover(epoch=epoch) == 1
    settle_recovered_unattended(authority_persistence(authority), epoch)
    [row] = store.admissions.list(session_id=sid, pending_only=False)
    return row


def test_kanban_card_fenced_unknown_across_owner_epochs_settles_interrupted(kanban_owner):
    """#134889 KB-8: a card attempt lost across an owner restart has nobody to resend it; the
    dispatcher's trusted marker makes boot recovery settle it interrupted instead of pausing."""
    from gateway.session_kanban import run_task

    owner = kanban_owner(_CONFIG)

    async def scenario():
        try:
            sid = (await run_task(owner.connection, owner.params))['session_id']
            row = _lose_across_restart(owner.authority, sid)
            assert (row.status, row.outcome) == ('terminal', 'interrupted'), row
            notices = [m['content'] for m in transcript_rows(owner.authority.persistence, sid)
                       if m.get('display_kind') == 'failed_turn']
            assert notices and 'automat' in notices[0].lower(), notices
        finally:
            await owner.close()

    asyncio.run(scenario())


def test_card_admitted_before_the_marker_keeps_pausing_and_retries_cleanly(kanban_owner, monkeypatch):
    """Upgrade compat: an attempt main committed without the marker resubmits its exact payload on
    retry (original receipt, no admission_conflict) and keeps today's pause when lost."""
    from gateway.session_kanban import run_task

    owner = kanban_owner(_CONFIG)
    authority = owner.authority
    real_submit = authority.submit

    async def unmarked_submit(actor, submission, **kwargs):
        kwargs.pop('_kanban_card', None)  # the admission main committed: no producer marker
        return await real_submit(actor, submission, **kwargs)

    async def scenario():
        try:
            monkeypatch.setattr(authority, 'submit', unmarked_submit)
            first = await run_task(owner.connection, owner.params)
            monkeypatch.setattr(authority, 'submit', real_submit)
            assert await run_task(owner.connection, owner.params) == first
            row = _lose_across_restart(authority, first['session_id'])
            assert row.status == 'unknown', row
        finally:
            await owner.close()

    asyncio.run(scenario())


def test_a_client_cannot_mint_the_kanban_card_marker(kanban_owner):
    """The marker is the dispatcher's, never a client payload field: session.submit and the
    authority's public payload both refuse it, so a person's turn can't opt out of the pause."""
    from gateway.session_contract import Submission
    from gateway.session_kanban import run_task
    from persistence.core.errors import AuthorityRefusal

    owner = kanban_owner(_CONFIG)
    authority = owner.authority

    async def scenario():
        try:
            sid = (await run_task(owner.connection, owner.params))['session_id']
            from gateway.session_contract import SessionRef
            ref = SessionRef(authority.profile_id, sid)
            forged = {'text': 'x', 'kanban_card_v1': {'task_id': owner.params['task_id'], 'run_id': owner.params['run_id']}}
            with pytest.raises(AuthorityRefusal) as refused:
                await authority.submit(owner.connection.actor, Submission('forged', ref, forged, 'queue'))
            assert refused.value.reason == 'invalid_params'
            with pytest.raises(AuthorityRefusal) as refused:
                owner.connection.subscriptions[sid] = object()
                owner.connection.submission(ref, {'session_id': sid, 'submission_id': 'f2', **forged})
            assert refused.value.reason == 'invalid_params'
        finally:
            await owner.close()

    asyncio.run(scenario())


def test_a_kanban_worker_pushes_its_branch_but_never_main(kanban_owner):
    """A card's turn is the dispatcher's: finite like `-q`, but no person asked for it."""
    from approval.gate import check_all_command_guards
    from gateway.session_authority import admission_row
    from gateway.session_contract import SessionRef
    from gateway.session_kanban import run_task
    from gateway.session_managed_worker import _bootstrap, worker_turn_scope
    from gateway.session_policy import policy_for_source

    owner = kanban_owner({**_CONFIG, 'approvals': {'mode': 'manual', 'single_query_mode': 'deny'}})
    authority = owner.authority

    async def scenario():
        try:
            sid = (await run_task(owner.connection, owner.params))['session_id']
            row = admission_row(authority.persistence.admissions.list(session_id=sid)[0])
            policy = policy_for_source(owner.runner, authority.sessions[sid].source)
            # A card admitted before cards were finite keeps its committed payload: the same turn.
            pre_finite = {**row, 'payload': {k: v for k, v in row['payload'].items() if k != 'finite'}}
            verdicts = []
            for admitted in (row, pre_finite):
                frame = _bootstrap(authority, SessionRef(authority.profile_id, sid), admitted, policy,
                                   {'execution_id': 'probe', 'session_id': sid})
                with worker_turn_scope(frame):
                    verdicts.append({command: check_all_command_guards(command, 'local')['approved']
                                     for command in ('git push origin feature-x', 'git push origin main',
                                                     'gh pr merge 5')})
            return verdicts
        finally:
            await owner.close()

    card = {'git push origin feature-x': True, 'git push origin main': False, 'gh pr merge 5': False}
    assert asyncio.run(scenario()) == [card, card]


@pytest.mark.parametrize('decision', ['once', 'deny'])
def test_webapp_worker_waits_for_gateway_approval(kanban_owner, monkeypatch, decision):
    from approval import gate
    from approval.context import set_current_session_key, reset_current_session_key
    from gateway.session_authority import admission_row
    from gateway.session_busy_controls import busy_config
    from gateway.session_contract import SessionRef
    from gateway.session_kanban import run_task
    from gateway.session_managed_worker import _bootstrap, worker_turn_scope
    from gateway.session_policy import policy_for_source

    owner = kanban_owner({**_CONFIG, 'webapp': {'enabled': True}, 'approvals': {'mode': 'manual'}})
    authority = owner.authority
    monkeypatch.setenv('HERMES_GATEWAY_SESSION', '1')
    asked = []

    async def scenario():
        try:
            sid = (await run_task(owner.connection, owner.params))['session_id']
            ref = SessionRef(authority.profile_id, sid)
            assert (await busy_config(owner.connection, ref, {'key': 'busy'}))['value'] == 'steer'
            row = admission_row(authority.persistence.admissions.list(session_id=sid)[0])
            policy = policy_for_source(owner.runner, authority.sessions[sid].source)
            frame = _bootstrap(authority, ref, row, policy, {'execution_id': 'probe', 'session_id': sid})
            route = frame['route']

            def answer(data):
                asked.append(data['request_id'])
                gate.resolve_gateway_approval(route, decision, request_id=data['request_id'])

            token = set_current_session_key(route)
            gate.register_gateway_notify(route, answer)
            try:
                with worker_turn_scope(frame):
                    result = gate.request_tool_approval('execute_code', 'review this')
                    assert asked and result['approved'] is (decision == 'once')
                    assert gate.check_all_command_guards('git push origin feature-x', 'local')['approved']
                    protected = gate.check_all_command_guards('git push origin main', 'local')
                    assert len(asked) == 2 and protected['approved'] is (decision == 'once')
            finally:
                gate.unregister_gateway_notify(route)
                reset_current_session_key(token)
        finally:
            await owner.close()

    asyncio.run(scenario())


@pytest.mark.parametrize('verb,status', [('steer', 'queued'), ('redirect', 'redirected')])
def test_kanban_correction_requires_worker_ack(kanban_owner, verb, status):
    import io
    import threading
    from agent.managed_worker import WorkerControls, WorkerChannel, encode_frame, read_frame
    from gateway.session_busy_controls import correct
    from gateway.session_contract import SessionRef
    from gateway.session_kanban import run_task
    from gateway.session_managed_worker import ManagedWorker, _pump
    from persistence.core.errors import AuthorityRefusal

    owner = kanban_owner(_CONFIG)
    authority = owner.authority

    async def scenario():
        pump = None
        try:
            sid = (await run_task(owner.connection, owner.params))['session_id']
            ref = SessionRef(authority.profile_id, sid)
            with pytest.raises(AuthorityRefusal, match='unsupported_control'):
                await owner.connection.submit(ref, {'text': 'another run', 'submission_id': 'duplicate'})
            worker = ManagedWorker(None)
            authority._managed_workers = {sid: worker}
            authority.executing[sid] = 3
            frames = asyncio.Queue()

            async def next_frame(*args, **kwargs):
                return await frames.get()

            worker.next_frame = next_frame
            params = {'text': 'Check the totals', 'execution_generation': 3}
            with pytest.raises(AuthorityRefusal, match='unsupported_control'):
                await correct(owner.connection, ref, params, verb=verb)
            frames.put_nowait({'type': 'card_controls_ready'})
            row = {'generation': 3, 'payload': {'kanban_card_v1': owner.params}}
            pump = asyncio.create_task(_pump(authority, ref, row, worker, None, {}))
            await asyncio.sleep(0)
            send = asyncio.create_task(correct(owner.connection, ref, params, verb=verb))
            command = await asyncio.to_thread(worker.commands.get, True, 3)
            assert not send.done()
            received = []

            def accept(text, submission):
                received.append((text, submission))
                return True

            output = io.BytesIO()
            controls = WorkerControls.__new__(WorkerControls)
            controls.card_agent = SimpleNamespace(**{verb: accept})
            controls.channel = WorkerChannel(output)
            controls.finish = threading.Event()
            controls.stopped = threading.Event()
            controls._read_controls(io.BytesIO(encode_frame(command) + encode_frame({'type': 'finish'})))
            frames.put_nowait(read_frame(io.BytesIO(output.getvalue())))
            result = await send
            assert result['status'] == status
            assert received == [(params['text'], result['submission_id'])]
            assert not worker.corrections
        finally:
            if pump:
                pump.cancel()
                await asyncio.gather(pump, return_exceptions=True)
            await owner.close()

    asyncio.run(scenario())
