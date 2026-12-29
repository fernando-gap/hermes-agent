import { cn, Codicon, host, useMutation, useQuery, useValue } from '@hermes/plugin-sdk'

import { fetchWorkerChats, routedToScope, useKanbanScope, workerChatsKey } from './api'
import { Avatar, errText, useKanban } from './ui'

export async function openWorkerChat(sessionId: string, profile: string, intent: 'in-place' | 'tab') {
  await host.openSession!(sessionId, {
    profile,
    intent,
    awaitHydration: true,
    forceResume: true,
    keepAllProfilesScope: true
  })
}

export function WorkerChats() {
  const k = useKanban()
  const scope = useKanbanScope()
  const focused = useValue(host.state.focusedStoredSessionId)
  const queryKey = workerChatsKey(scope)
  const { data } = useQuery({
    queryKey,
    enabled: query => typeof host.openSession === 'function' && routedToScope(query),
    queryFn: fetchWorkerChats,
    // The event socket follows the selected board. Also discover runs on other boards.
    refetchInterval: 15_000,
    retry: false
  })
  const open = useMutation({
    mutationFn: async ({ session_id, profile }: { session_id: string; profile: string }) => {
      if (routedToScope({ queryKey })) await openWorkerChat(session_id, profile, 'in-place')
    },
    onError: err => host.notify({ kind: 'error', message: errText(err) })
  })

  if (!data?.chats.length || !host.openSession) return null

  return (
    <section aria-label={k.nav} className="mx-2 max-h-[25vh] shrink-0 overflow-y-auto">
      <h3 className="flex items-center gap-1.5 px-2 py-1 text-xs font-medium text-(--ui-text-secondary)">
        <Codicon name="project" />
        {k.nav}
        <span className="tabular-nums">{data.chats.length}</span>
      </h3>
      {data.chats.map(chat => (
        <button
          key={chat.session_id}
          aria-current={focused === chat.session_id ? 'page' : undefined}
          className={cn(
            'flex w-full items-center gap-2 rounded-md px-2 py-1 text-left hover:bg-(--chrome-action-hover)',
            focused === chat.session_id && 'bg-(--chrome-action-hover)'
          )}
          disabled={open.isPending && open.variables?.session_id === chat.session_id}
          onClick={() => open.mutate(chat)}
          title={chat.title}
          type="button"
        >
          <Avatar name={chat.profile} />
          <span className="min-w-0">
            <span className="block truncate text-sm">{chat.title}</span>
            <span className="block truncate text-xs text-(--ui-text-secondary)">
              {chat.profile} · {chat.board}
            </span>
          </span>
        </button>
      ))}
    </section>
  )
}
