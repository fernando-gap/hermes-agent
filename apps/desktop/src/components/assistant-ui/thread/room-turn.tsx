import {
  AssistantRuntimeProvider,
  MessagePrimitive,
  type ThreadMessage,
  ThreadPrimitive,
  useExternalStoreRuntime,
  useMessagePartText
} from '@assistant-ui/react'
import { useMemo } from 'react'

import type { RoomTurnPreview } from '../../../../../shared/src/gateway-contract.generated'
import { MessageTextContent } from '@/components/assistant-ui/markdown-text'
import { ToolFallback, ToolRecordViewContext } from '@/components/assistant-ui/tool/fallback'
import { MESSAGE_PARTS_COMPONENTS } from './message-parts'

export type { RoomTurnPreview }

// Keep the room's restrictions on media, links and directives during streaming too.
function RoomText() {
  const { text } = useMessagePartText()
  return <MessageTextContent media={false} previewOnly text={text} />
}

const parts = { ...MESSAGE_PARTS_COMPONENTS, Text: RoomText, tools: { Fallback: ToolFallback } }
const components = { Message: () => <MessagePrimitive.Parts components={parts} /> }

export function RoomTurn({ id, preview }: { id: string; preview: RoomTurnPreview }) {
  const messages = useMemo<ThreadMessage[]>(() => [{
    id,
    role: 'assistant',
    createdAt: new Date(0),
    status: { type: 'running' },
    metadata: { unstable_state: null, unstable_annotations: [], unstable_data: [], steps: [], custom: {} },
    content: preview.parts.map((part, index) => part.kind === 'tool' ? {
      type: 'tool-call' as const,
      toolCallId: `${id}:${index}`,
      toolName: part.name || 'tool',
      ...(part.targets?.length ? { toolResultMetadata: { roomTargets: part.targets } } : {}),
      args: {},
      argsText: '',
      isError: part.status === 'error',
      ...(part.status === 'running' ? {} : { result: {} })
    } : { type: part.kind, text: part.text ?? '' })
  }], [id, preview])
  const runtime = useExternalStoreRuntime<ThreadMessage>({ messages, isRunning: true, onNew: async () => {} })

  return <div data-slot="aui_thread-content" className="grid min-w-0 max-w-none! gap-1 px-0!">
    <ToolRecordViewContext.Provider value>
      <AssistantRuntimeProvider runtime={runtime}>
        <ThreadPrimitive.Messages components={components} />
      </AssistantRuntimeProvider>
    </ToolRecordViewContext.Provider>
  </div>
}
