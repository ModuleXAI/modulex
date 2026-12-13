/**
 * Per-key throttle tracker for high-frequency events
 * Tracks last execution time per key and skips if within throttle interval
 *
 * Memory footprint: ~50 bytes per active user
 * 10,000 concurrent users = ~500KB (negligible)
 */
class ThrottleTracker {
  private lastExecuted: Map<string, number> = new Map();
  private intervalMs: number;
  private cleanupTimer: NodeJS.Timeout | null = null;
  private readonly maxEntries: number;

  constructor(intervalMs: number, maxEntries = 100000) {
    this.intervalMs = intervalMs;
    this.maxEntries = maxEntries;
  }

  /**
   * Check if action should be throttled
   * @returns true if should execute, false if should skip
   */
  shouldExecute(key: string): boolean {
    const now = Date.now();
    const lastTime = this.lastExecuted.get(key);

    if (lastTime && now - lastTime < this.intervalMs) {
      return false;
    }

    // Safety: prevent unbounded growth in case of attack
    if (this.lastExecuted.size >= this.maxEntries) {
      this.cleanup();
    }

    this.lastExecuted.set(key, now);
    return true;
  }

  /**
   * Remove a specific key (call on user disconnect)
   */
  remove(key: string): void {
    this.lastExecuted.delete(key);
  }

  /**
   * Clean up old entries to prevent memory leak
   */
  cleanup(): void {
    const now = Date.now();
    const threshold = this.intervalMs * 10; // 500ms for cursor throttle

    for (const [key, time] of this.lastExecuted) {
      if (now - time > threshold) {
        this.lastExecuted.delete(key);
      }
    }
  }

  /**
   * Start periodic cleanup
   */
  startCleanup(intervalMs = 30000): void {
    if (this.cleanupTimer) return;
    this.cleanupTimer = setInterval(() => this.cleanup(), intervalMs);
    // Prevent timer from keeping process alive
    this.cleanupTimer.unref();
  }

  /**
   * Stop cleanup and clear all entries (for graceful shutdown)
   */
  shutdown(): void {
    if (this.cleanupTimer) {
      clearInterval(this.cleanupTimer);
      this.cleanupTimer = null;
    }
    this.lastExecuted.clear();
  }

  /**
   * Get current entry count (for monitoring)
   */
  get size(): number {
    return this.lastExecuted.size;
  }
}

// Cursor move throttle: 50ms per user, max 100k entries
export const cursorThrottle = new ThrottleTracker(50, 100000);

// Start periodic cleanup (every 30 seconds)
cursorThrottle.startCleanup(30000);
