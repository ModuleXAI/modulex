import pino from 'pino';

// Never serialize socket packets, authorization headers, queries, or exception objects.
export const logger = pino({
  level: process.env.NODE_ENV === 'test' ? 'silent' : 'warn',
  base: undefined,
  hooks: {
    logMethod(_args, method, level) {
      method.call(this, level >= 50 ? 'Realtime operation failed' : 'Realtime operation warning');
    },
  },
});
