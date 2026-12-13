// Modified for the self-hosted version of ModuleX.
/** Local UI events have no remote analytics or error reporting destination. */
export const track = (..._args: unknown[]) => {}
export const captureException = (..._args: unknown[]) => {}
export const identifyUser = (..._args: unknown[]) => {}
export const groupOrganization = (..._args: unknown[]) => {}
export const resetAnalytics = () => {}
