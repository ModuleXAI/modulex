import { RateLimiterRedis } from 'rate-limiter-flexible';
import type { Socket } from '../types/socket.js';
import { redis } from '../lib/redis.js';
import { config } from '../config/index.js';
import { logger } from '../utils/logger.js';

const rateLimiter = new RateLimiterRedis({
  storeClient: redis.client,
  keyPrefix: 'ws_rl',
  points: config.RATE_LIMIT_POINTS,
  duration: config.RATE_LIMIT_DURATION,
});

export async function checkRateLimit(socket: Socket): Promise<boolean> {
  try {
    await rateLimiter.consume(socket.data.userId);
    return true;
  } catch (err) {
    // rate-limiter-flexible rejects two different ways:
    //  - limit exceeded -> a RateLimiterRes carrying `msBeforeNext` (ms until
    //    the next point frees up). This is the genuine rate-limit case.
    //  - Redis/store failure -> a plain Error (no `msBeforeNext`).
    // We keep the existing fail-closed behaviour for both (emit `rate_limited`,
    // block the op) but only surface a retry hint when the limiter actually
    // told us how long to wait. `rate_limited` is an intentionally distinct,
    // transport-level token (NOT the backend's usage `rate_limit_exceeded`);
    // the FE handles ws-transport throttling separately from backend 429s.
    const retryAfterMs = readRetryAfterMs(err);

    logger.warn({ userId: socket.data.userId, retryAfterMs }, 'Rate limit exceeded');
    socket.emit('error', {
      code: 'rate_limited',
      message: 'Too many requests. Please slow down.',
      ...(retryAfterMs !== undefined ? { retryAfterMs } : {}),
    });
    return false;
  }
}

/**
 * Safely read `msBeforeNext` from a rejected `rateLimiter.consume()` value.
 * Returns a non-negative integer of milliseconds when the rejection is a
 * RateLimiterRes (limit exceeded), or undefined for store errors / unexpected
 * shapes so callers can omit the hint rather than emit a misleading one.
 *
 * Exported for unit testing; not part of the public middleware surface.
 */
export function readRetryAfterMs(err: unknown): number | undefined {
  if (
    typeof err === 'object' &&
    err !== null &&
    'msBeforeNext' in err &&
    typeof (err as { msBeforeNext: unknown }).msBeforeNext === 'number'
  ) {
    const ms = (err as { msBeforeNext: number }).msBeforeNext;
    return Number.isFinite(ms) ? Math.max(0, Math.ceil(ms)) : undefined;
  }
  return undefined;
}

export function createRateLimitedHandler<T extends unknown[]>(
  handler: (socket: Socket, ...args: T) => void | Promise<void>
): (socket: Socket, ...args: T) => Promise<void> {
  return async (socket: Socket, ...args: T) => {
    if (await checkRateLimit(socket)) {
      await handler(socket, ...args);
    }
  };
}
