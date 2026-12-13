import { describe, it, expect } from 'vitest';
import { readRetryAfterMs } from '../src/middleware/rateLimit.js';

// P1-1: the ws transport rate-limit deny surfaces a retry hint derived from the
// rejected RateLimiterRes.msBeforeNext. These tests pin the derivation/guards so
// the hint is only emitted when the limiter actually told us how long to wait.

describe('readRetryAfterMs', () => {
  it('returns msBeforeNext for a RateLimiterRes-like rejection (limit exceeded)', () => {
    // Shape mirrors rate-limiter-flexible's RateLimiterRes on consume-over-limit.
    const res = { msBeforeNext: 4200, remainingPoints: 0, consumedPoints: 101, isFirstInDuration: false };
    expect(readRetryAfterMs(res)).toBe(4200);
  });

  it('rounds fractional milliseconds up so the FE never under-waits', () => {
    expect(readRetryAfterMs({ msBeforeNext: 1500.2 })).toBe(1501);
  });

  it('clamps negative msBeforeNext to 0', () => {
    expect(readRetryAfterMs({ msBeforeNext: -5 })).toBe(0);
  });

  it('returns undefined for non-finite msBeforeNext (NaN / Infinity)', () => {
    expect(readRetryAfterMs({ msBeforeNext: NaN })).toBeUndefined();
    expect(readRetryAfterMs({ msBeforeNext: Infinity })).toBeUndefined();
  });

  it('returns undefined for a plain Error (Redis/store failure path)', () => {
    // rate-limiter-flexible rejects with an Error (no msBeforeNext) when the
    // store fails; we must NOT emit a misleading retry hint in that case.
    expect(readRetryAfterMs(new Error('redis down'))).toBeUndefined();
  });

  it('returns undefined for null/undefined/primitive rejections', () => {
    expect(readRetryAfterMs(null)).toBeUndefined();
    expect(readRetryAfterMs(undefined)).toBeUndefined();
    expect(readRetryAfterMs('rate limited')).toBeUndefined();
    expect(readRetryAfterMs(429)).toBeUndefined();
  });

  it('returns undefined when msBeforeNext is present but not a number', () => {
    expect(readRetryAfterMs({ msBeforeNext: '4200' })).toBeUndefined();
  });
});
