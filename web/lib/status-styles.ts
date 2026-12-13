// App-wide semantic status palette. Values come from the sampled status ramp
// tokens in app/globals.css (--status-*-{0,1,br}; new_design_samples/
// node_status_colors_*), which theme automatically — no dark: forks needed.
// Kind → hue: success→success, processing/info→info, warning→warning,
// error→danger, pending→pending, archived→neutral.
// Class strings stay literal so Tailwind's static scan generates them.

export type StatusKind =
  | 'success'
  | 'processing'
  | 'warning'
  | 'error'
  | 'pending'
  | 'archived'
  | 'info'

export const statusBadgeClass: Record<StatusKind, string> = {
  success: 'bg-(--status-success-0) text-(--status-success-1)',
  processing: 'bg-(--status-info-0) text-(--status-info-1)',
  warning: 'bg-(--status-warning-0) text-(--status-warning-1)',
  error: 'bg-(--status-danger-0) text-(--status-danger-1)',
  pending: 'bg-(--status-pending-0) text-(--status-pending-1)',
  archived: 'bg-(--status-neutral-0) text-(--status-neutral-1)',
  info: 'bg-(--status-info-0) text-(--status-info-1)'
}

export const statusDotClass: Record<StatusKind, string> = {
  success: 'bg-(--status-success-1)',
  processing: 'bg-(--status-info-1)',
  warning: 'bg-(--status-warning-1)',
  error: 'bg-(--status-danger-1)',
  pending: 'bg-(--status-pending-1)',
  archived: 'bg-(--status-neutral-1)',
  info: 'bg-(--status-info-1)'
}

export const statusTextClass: Record<StatusKind, string> = {
  success: 'text-(--status-success-1)',
  processing: 'text-(--status-info-1)',
  warning: 'text-(--status-warning-1)',
  error: 'text-(--status-danger-1)',
  pending: 'text-(--status-pending-1)',
  archived: 'text-(--status-neutral-1)',
  info: 'text-(--status-info-1)'
}

export const statusBorderClass: Record<StatusKind, string> = {
  success: 'border-(--status-success-br)',
  processing: 'border-(--status-info-br)',
  warning: 'border-(--status-warning-br)',
  error: 'border-(--status-danger-br)',
  pending: 'border-(--status-pending-br)',
  archived: 'border-(--status-neutral-br)',
  info: 'border-(--status-info-br)'
}

export function successRateKind(rate: number): StatusKind {
  return rate >= 90 ? 'success' : rate >= 70 ? 'warning' : 'error'
}
