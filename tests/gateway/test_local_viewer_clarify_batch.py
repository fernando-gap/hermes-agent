"""A classic-CLI viewer's clarify batch goes out as ONE ``clarify`` request (main's batch panel shows
every question at once); the messaging path still asks one card per question."""
import threading
import time
from types import SimpleNamespace

from gateway.config import Platform


class _Peer:
    def __init__(self):
        self.frames = []

    def write(self, frame):
        self.frames.append(frame)
        return True

    def close(self):
        pass


def _turn():
    from gateway.session_events import SessionEvents
    events, peer = SessionEvents(), _Peer()
    events.fanout.attach(peer)
    authority = SimpleNamespace(sessions={'s1': SimpleNamespace(event_stream=events)})
    turn = SimpleNamespace(_approval_owner=(authority, 's1', 1), _ctx=SimpleNamespace(
        source=SimpleNamespace(platform=Platform.LOCAL), agent_holder=[SimpleNamespace(_interrupt_requested=False)]))
    return turn, peer


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline
        time.sleep(0.01)


QUESTIONS = [{'qid': 'q0', 'question': 'colour?', 'choices': ['red', 'blue'], 'multi_select': False},
             {'qid': 'q1', 'question': 'size?', 'choices': None, 'multi_select': False}]


def test_batch_is_one_request_and_the_panels_answers_return(monkeypatch):
    from gateway.session_clarify_batch import ask_clarify_batch
    from gateway.session_server_requests import resolve
    turn, peer = _turn()
    out = {}
    worker = threading.Thread(target=lambda: out.update(ask_clarify_batch(turn, QUESTIONS)))
    worker.start()
    _wait_for(lambda: any(f.get('method') == 'clarify' for f in peer.frames))
    requests = [f for f in peer.frames if f.get('method') == 'clarify']
    assert len(requests) == 1
    params = requests[0]['params']
    assert params == {'session_id': 's1', 'questions': [
        {'qid': 'q0', 'question': 'colour?', 'choices': ['red', 'blue'], 'multi_select': False},
        {'qid': 'q1', 'question': 'size?', 'multi_select': False}]}
    from tui_gateway.contracts.registry import SERVER_REQUESTS, validate_params
    assert validate_params(SERVER_REQUESTS['clarify'], params)[1] is None
    resolve({'jsonrpc': '2.0', 'id': requests[0]['id'],
             'result': {'answers': {'q0': 'red', 'q1': None, 'zz': 'x'}, 'outcome': 'submitted'}})
    worker.join(5)
    assert out == {'answers': {'q0': 'red', 'q1': None}, 'outcome': 'submitted'}


def test_runner_routes_a_classic_cli_turn_to_the_batch(monkeypatch):
    from gateway import run_turn_progress, run_turn_runner, session_cli_turn
    import gateway.session_clarify_batch as batch
    monkeypatch.setattr(run_turn_progress, 'local_viewer_turn', lambda turn: True)
    monkeypatch.setattr(run_turn_runner, '_finite_viewer_turn', lambda: False)
    monkeypatch.setattr(batch, 'ask_clarify_batch', lambda turn, qs: {'answers': {'q0': 'blue'}, 'outcome': 'submitted'})
    runner = run_turn_runner.TurnRunner.__new__(run_turn_runner.TurnRunner)
    runner._ctx = SimpleNamespace(inbound_message_id='adm-1', source=SimpleNamespace(platform=Platform.LOCAL))
    runner._ask_clarify_question = lambda *a, **k: (_ for _ in ()).throw(AssertionError('per-card path used'))
    with session_cli_turn.cli_turn_scope('adm-1', {'clarify_batch': True}):
        assert runner._clarify_callback_sync(QUESTIONS) == {'answers': {'q0': 'blue'}, 'outcome': 'submitted'}


def test_a_cli_source_turn_the_classic_cli_did_not_submit_keeps_one_card_per_question(monkeypatch):
    """A ``cli``-source session is also driven by editors (ACP) and raw WebSocket viewers that answer
    ``clarify.request`` cards, never the batch ``clarify`` server request: only a turn the classic
    CLI submitted with ``clarify_batch`` goes to main's batch panel."""
    from gateway import run_turn_progress, run_turn_runner
    from gateway import session_cli_turn
    import gateway.session_clarify_batch as batch
    monkeypatch.setattr(run_turn_progress, 'local_viewer_turn', lambda turn: True)
    monkeypatch.setattr(run_turn_runner, '_finite_viewer_turn', lambda: False)
    monkeypatch.setattr(batch, 'ask_clarify_batch', lambda *a: (_ for _ in ()).throw(AssertionError('batch path used')))
    runner = run_turn_runner.TurnRunner.__new__(run_turn_runner.TurnRunner)
    runner._ctx = SimpleNamespace(inbound_message_id='adm-1', source=SimpleNamespace(platform=Platform.LOCAL))
    asked = []
    runner._ask_clarify_question = lambda question, *a, **k: asked.append(question) or ('blue', True)
    with session_cli_turn.cli_turn_scope('adm-1', {'api_text': 'x'}):
        reply = runner._clarify_callback_sync(QUESTIONS)
    assert asked == ['colour?', 'size?']
    assert reply == {'answers': {'q0': 'blue', 'q1': 'blue'}, 'outcome': 'submitted'}


def test_native_form_returns_revised_answers_without_a_second_prompt(monkeypatch):
    from gateway import run_turn_runner
    monkeypatch.setattr(run_turn_runner, '_finite_viewer_turn', lambda: False)
    runner = run_turn_runner.TurnRunner.__new__(run_turn_runner.TurnRunner)
    runner._ctx = _turn()[0]._ctx
    runner._approval_owner = _turn()[0]._approval_owner
    calls = []

    def answer(*args, form_questions, **kwargs):
        calls.append(form_questions)
        return 'hermes-clarify-v1:["red","small"]', True

    runner._ask_clarify_question = answer
    assert runner._clarify_callback_sync(QUESTIONS) == {
        'answers': {'q0': 'red', 'q1': 'small'}, 'outcome': 'submitted'}
    assert calls == [QUESTIONS]


def test_managed_worker_form_includes_skipped_questions(monkeypatch):
    from agent.managed_worker import WorkerControls
    from gateway import session_finite
    monkeypatch.setattr(session_finite, 'headless_finite_turn', lambda: False)
    controls = WorkerControls.__new__(WorkerControls)
    controls.takes_clarify_form = True
    calls = []

    def answer(*args, form_questions):
        calls.append(form_questions)
        return 'hermes-clarify-v1:[null,"large"]'

    controls._ask = answer
    assert controls.clarify(QUESTIONS) == {'answers': {'q0': None, 'q1': 'large'}, 'outcome': 'submitted'}
    assert calls == [QUESTIONS]


def test_managed_prompt_publishes_the_set_and_accepts_one_response():
    from gateway.session_events import SessionEvents
    from gateway.session_managed_worker import _prompt_frame
    from gateway.session_pending_controls import PendingControls
    controls = PendingControls(SessionEvents())
    ref = SimpleNamespace(session_id='s1')
    authority = SimpleNamespace(sessions={'s1': SimpleNamespace(controls=controls)},
                                register_clarify=controls.register_clarify)
    responses = []
    worker = SimpleNamespace(respond=lambda *args: responses.append(args))
    frame = dict(type='clarify', prompt_id='c1', question='colour?', choices=['red', 'blue'],
                 multi_select=False, form_questions=QUESTIONS)
    assert _prompt_frame(authority, ref, {'generation': 1}, worker, frame)
    prompt = controls.pending['c1'][1]
    assert [q['question'] for q in prompt['form_questions']] == ['colour?', 'size?']
    value = 'hermes-clarify-v1:["red","large"]'
    controls.respond('s1', 1, 'c1', {'answer': value}, kind='clarify')
    assert responses == [('clarify', 'c1', value)]
