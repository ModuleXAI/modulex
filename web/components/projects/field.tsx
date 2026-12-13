'use client'

import { Label } from '@/components/ui/label'
import { cn } from '@/lib/utils'

/**
 * Label + control + hint/error row, wired for the *Copy conventions* contract:
 * required fields carry a visible asterisk, optional fields say "(optional)",
 * and errors reach assistive tech through aria-describedby on the control.
 *
 * The control renders via a child function so the caller stays in charge of
 * which primitive it is (Input, Textarea, Select, a picker) while the wiring
 * ids stay in one place.
 */
export function Field({
  id,
  label,
  required,
  optional,
  hint,
  error,
  className,
  children,
}: {
  id: string
  label: string
  required?: boolean
  optional?: boolean
  hint?: React.ReactNode
  error?: string | null
  className?: string
  children: (props: {
    id: string
    'aria-invalid': boolean | undefined
    'aria-describedby': string | undefined
    required: boolean | undefined
  }) => React.ReactNode
}) {
  const hintId = hint ? `${id}-hint` : undefined
  const errorId = error ? `${id}-error` : undefined
  const describedBy = [errorId, hintId].filter(Boolean).join(' ') || undefined

  return (
    <div className={cn('space-y-1.5', className)}>
      <Label htmlFor={id}>
        {label}
        {required && (
          <span className="text-destructive" aria-hidden="true">
            {' '}
            *
          </span>
        )}
        {optional && <span className="text-(--text-tier-3)"> (optional)</span>}
      </Label>

      {children({
        id,
        'aria-invalid': error ? true : undefined,
        'aria-describedby': describedBy,
        required: required || undefined,
      })}

      {error ? (
        <p id={errorId} className="px-1 text-xs text-destructive">
          {error}
        </p>
      ) : (
        hint && (
          <p id={hintId} className="px-1 text-xs text-(--text-tier-3)">
            {hint}
          </p>
        )
      )}
    </div>
  )
}

/** Section heading inside a project form or tab — sentence case, tier-2. */
export function FormSection({
  title,
  description,
  children,
  className,
}: {
  title: string
  description?: React.ReactNode
  children: React.ReactNode
  className?: string
}) {
  return (
    <section className={cn('space-y-3', className)}>
      <div className="space-y-1">
        <h3 className="text-sm font-medium text-(--text-primary)">{title}</h3>
        {description && (
          <p className="text-xs text-(--text-secondary)">{description}</p>
        )}
      </div>
      {children}
    </section>
  )
}
