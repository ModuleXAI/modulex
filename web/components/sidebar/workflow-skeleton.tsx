export function WorkflowSkeleton() {
  const widths = ['75%', '60%', '80%', '70%', '65%', '85%']

  return (
    <div className="space-y-2 pl-1 py-2" role="status" aria-label="Loading workflows" aria-busy="true">
      {widths.map((width, idx) => (
        <div
          key={idx}
          className="h-auto py-1.5 pl-2 pr-8 rounded-md"
          aria-hidden="true"
        >
          <div className="flex items-center gap-2 w-full">
            {/* Dot skeleton */}
            <div className="w-1 h-1 rounded-full bg-fill-1 motion-safe:animate-pulse flex-shrink-0" />

            {/* Text skeleton with shimmer effect */}
            <div
              className="relative overflow-hidden h-3.5 rounded bg-fill-1"
              style={{ width }}
            >
              <div
                className="absolute inset-0 bg-linear-to-r from-transparent via-(--foreground)/8 to-transparent motion-reduce:hidden"
                style={{
                  transform: 'translateX(-100%)',
                  animation: `shimmer 1.2s ease-in-out infinite`,
                  animationDelay: `${idx * 0.05}s`
                }}
              />
            </div>
          </div>
        </div>
      ))}
    </div>
  )
}
