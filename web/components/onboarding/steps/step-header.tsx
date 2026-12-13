/**
 * Shared step heading. The ids are the Dialog's aria-labelledby /
 * aria-describedby targets, and the h2 (tabIndex -1) is where the shell moves
 * focus on step change so screen readers announce each step.
 */
export function StepHeader({
  title,
  description,
}: {
  title: string
  description: string
}) {
  return (
    <div className="space-y-1.5">
      <h2
        id="onboarding-step-title"
        tabIndex={-1}
        className="text-2xl font-semibold tracking-tight text-foreground outline-none"
      >
        {title}
      </h2>
      <p id="onboarding-step-desc" className="text-sm text-muted-foreground">
        {description}
      </p>
    </div>
  )
}
