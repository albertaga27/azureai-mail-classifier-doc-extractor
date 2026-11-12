import { RedisStore } from 'connect-redis';
import { createClient } from 'redis';
import { createIdentity, createPortal } from './app.mjs';
import { loadConfig } from './config.mjs';

try {
  const config = loadConfig();
  let redis;
  let store;
  let identity;
  if (config.mode === 'oidc') {
    redis = createClient({ url: config.redisUrl, socket: { connectTimeout: 10_000, reconnectStrategy: false } });
    redis.on('error', () => console.error('Portal session store is unavailable'));
    await redis.connect();
    store = new RedisStore({ client: redis, prefix: 'claims-portal:' });
    identity = await createIdentity(config);
  }
  const app = createPortal(config, { store, identity });
  const server = app.listen(config.port, config.host, () => {
    console.log(`Claims review portal listening on port ${config.port}; access mode: ${config.mode}`);
  });
  for (const signal of ['SIGINT', 'SIGTERM']) {
    process.once(signal, () => {
      server.close(async () => {
        app.locals.sessionStore.stopInterval?.();
        await redis?.close();
        process.exit(0);
      });
      server.closeIdleConnections();
      setTimeout(() => process.exit(1), 10_000).unref();
    });
  }
} catch (error) {
  console.error(error instanceof Error && !error.cause ? error.message : 'Portal configuration or authentication initialization failed');
  process.exitCode = 1;
}