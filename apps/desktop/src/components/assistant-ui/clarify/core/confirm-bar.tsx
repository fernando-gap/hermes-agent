'use client'

import { Button } from '@/components/ui/button'
import { useI18n } from '@/i18n'
import { ChevronLeft, ChevronRight, Loader2 } from '@/lib/icons'

export function ClarifyConfirmBar({
  active,
  count,
  onNavigate,
  canConfirm,
  disabled,
  onSkip,
  submitting
}: {
  active: number
  count: number
  onNavigate: (index: number) => void
  canConfirm: boolean
  disabled: boolean
  onSkip: () => void
  submitting: boolean
}) {
  const { t } = useI18n()
  const copy = t.assistant.clarify

  return (
    <div className="flex flex-wrap items-center justify-end gap-1">
      <Button disabled={disabled} onClick={onSkip} size="xs" type="button" variant="text">
        {copy.skip}
      </Button>
      {count > 1 && (
        <>
          <Button aria-label={copy.previousQuestion} title={copy.previousQuestion} disabled={disabled || active === 0}
            onClick={() => onNavigate(active - 1)} size="xs" type="button" variant="text">
            <ChevronLeft aria-hidden />
          </Button>
          <span aria-live="polite" className="text-xs tabular-nums">{active + 1}/{count}</span>
          <Button aria-label={copy.nextQuestion} title={copy.nextQuestion} disabled={disabled || active === count - 1}
            onClick={() => onNavigate(active + 1)} size="xs" type="button" variant="text">
            <ChevronRight aria-hidden />
          </Button>
        </>
      )}
      <Button disabled={disabled || !canConfirm} size="xs" type="submit">
        {submitting ? (
          <Loader2 className="animate-spin" />
        ) : (
          <>
            {copy.confirmAndContinueLabel}
            <span aria-hidden className="ml-0.5 text-[0.625rem] opacity-70">
              ⏎
            </span>
          </>
        )}
      </Button>
    </div>
  )
}
