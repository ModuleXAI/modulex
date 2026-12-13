import { z } from 'zod';
const envSchema = z.object({
  PORT: z.string().default('3001').transform(Number),
  NODE_ENV: z.enum(['development', 'local', 'staging', 'production', 'test']).default('development'),

  // Database
  FRONTEND_URL: z.string().url(),
  DATABASE_URL: z.string().url(),

  // Redis
  REDIS_URL: z.string().url(),


  // Rate Limiting
  RATE_LIMIT_POINTS: z.string().default('100').transform(Number),
  RATE_LIMIT_DURATION: z.string().default('60').transform(Number),

  // Logging
  LOG_LEVEL: z.enum(['trace', 'debug', 'info', 'warn', 'error', 'fatal']).default('info'),

});

const parsed = envSchema.safeParse(process.env);

if (!parsed.success) {
  console.error('Realtime configuration is invalid.');
  process.exit(1);
}

export const config = parsed.data;
