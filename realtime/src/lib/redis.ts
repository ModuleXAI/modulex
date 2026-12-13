import IORedis from 'ioredis';
import { config } from '../config/index.js';
import { logger } from '../utils/logger.js';

// Get the Redis constructor
const Redis = IORedis.default ?? IORedis;
type RedisInstance = InstanceType<typeof Redis>;

class RedisClient {
  private static instance: RedisClient;

  public client: RedisInstance;
  public subscriber: RedisInstance;
  public publisher: RedisInstance;

  private constructor() {
    const options = {
      maxRetriesPerRequest: 3,
      retryDelayOnFailover: 100,
      lazyConnect: true,
    };

    this.client = new Redis(config.REDIS_URL, options);
    this.subscriber = new Redis(config.REDIS_URL, options);
    this.publisher = new Redis(config.REDIS_URL, options);

    this.setupEventHandlers();
  }

  static getInstance(): RedisClient {
    if (!RedisClient.instance) {
      RedisClient.instance = new RedisClient();
    }
    return RedisClient.instance;
  }

  private setupEventHandlers(): void {
    const clients = [
      { name: 'client', redis: this.client },
      { name: 'subscriber', redis: this.subscriber },
      { name: 'publisher', redis: this.publisher },
    ];

    clients.forEach(({ name, redis }) => {
      redis.on('connect', () => {
        logger.info(`Redis ${name} connected`);
      });

      redis.on('error', (err: Error) => {
        logger.error({ err }, `Redis ${name} error`);
      });

      redis.on('close', () => {
        logger.warn(`Redis ${name} connection closed`);
      });
    });
  }

  async connect(): Promise<void> {
    await Promise.all([
      this.client.connect(),
      this.subscriber.connect(),
      this.publisher.connect(),
    ]);
  }

  async disconnect(): Promise<void> {
    await Promise.all([
      this.client.quit(),
      this.subscriber.quit(),
      this.publisher.quit(),
    ]);
  }
}

export const redis = RedisClient.getInstance();
