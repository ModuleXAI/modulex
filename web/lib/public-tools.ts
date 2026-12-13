/** Public APIs that require no account or key. Keep in sync with the tool catalog. */
export function isPublicTool(name: string): boolean {
  return name === 'instacart' || name === 'hackernews'
}
