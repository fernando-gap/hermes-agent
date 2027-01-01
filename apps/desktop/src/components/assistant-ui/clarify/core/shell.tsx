'use client'

import type { ComponentProps } from 'react'

import { WIDGET_SHELL_CLASS } from '@/components/chat/widget-shell'
import type { MessageQuestion } from '@/lib/icons'
import { cn } from '@/lib/utils'

// field-sizing on top of Textarea's shared chrome; kill min-h-16 for one-liners.
export const CLARIFY_TEXTAREA_CLASS = 'field-sizing-content max-h-40 min-h-0 resize-none whitespace-pre-wrap wrap-anywhere'

export const CLARIFY_SHELL_CLASS = `${WIDGET_SHELL_CLASS} min-w-0 grid-cols-1 whitespace-normal wrap-anywhere text-[length:var(--conversation-text-font-size)] text-(--ui-text-primary)`

// Keep code indentation but let long paths wrap within the question column.
export const CLARIFY_MARKDOWN_CLASS =
  'min-w-0 flex-1 whitespace-normal wrap-anywhere [&_code]:whitespace-pre-wrap [&_code]:wrap-anywhere [&_pre]:whitespace-pre-wrap [&_pre]:wrap-anywhere [&_p]:whitespace-pre-line'

export const CLARIFY_ICON_CLASS = 'mt-px size-4 shrink-0 text-(--ui-text-tertiary)'

export function ClarifyShell({ children, className, ...props }: ComponentProps<'div'>) {
  return (
    <div className={cn(CLARIFY_SHELL_CLASS, className)} data-slot="clarify-inline" {...props}>
      {children}
    </div>
  )
}

export function ClarifyLine({
  children,
  className,
  icon: Icon,
  ...props
}: ComponentProps<'div'> & { icon: typeof MessageQuestion }) {
  return (
    <div className={cn('flex items-start gap-2', className)} {...props}>
      <div className="min-w-0 flex-1">{children}</div>
      <Icon aria-hidden className={CLARIFY_ICON_CLASS} />
    </div>
  )
}
