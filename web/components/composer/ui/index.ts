/**
 * Composer UI primitives.
 *
 * These are intentionally NOT general-purpose UI components — they encode the
 * Composer Chat visual contract (spacing, dot/label pairing, prose rhythm,
 * card chrome). Consumers outside `components/composer/` should stick to
 * `components/ui/` primitives instead.
 */

export {
  ComposerStatusBadge,
  ComposerStatusDot,
  ComposerStatusLabel,
  getStatusVisual,
} from './composer-status'
export type { ComposerStatusKind } from './composer-status'

export { ComposerDataBlock } from './composer-data-block'
export { ComposerToolCard } from './composer-tool-card'
export { ComposerProse } from './composer-prose'
export { ComposerEmptyState } from './composer-empty-state'
export { ComposerSurface } from './composer-surface'
export { ChoicePromptShell } from './composer-choice-shell'
export type { ChoicePromptShellProps } from './composer-choice-shell'
export { SkipHint } from './skip-hint'
