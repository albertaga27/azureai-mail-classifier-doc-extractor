import { randomBytes } from 'node:crypto';
import { hostedEnvironment, services, upstreamUrl } from './policy.mjs';

export function loadConfig(env = process.env) {
  const mode = env.PORTAL_AUTH_MODE || 'locked';
  if (!['locked', 'local', 'oidc'].includes(mode)) throw new Error('Unsupported PORTAL_AUTH_MODE');
  const authBasePath = env.PORTAL_AUTH_BASE_PATH || '/auth';
  if (!['/auth', '/api/auth'].includes(authBasePath)) throw new Error('Unsupported PORTAL_AUTH_BASE_PATH');
  const backendHost = env.PORTAL_BACKEND_HOST || '';
  if (backendHost && !/^[a-z0-9-]+(?:\.[a-z0-9-]+)+$/i.test(backendHost)) throw new Error('Invalid PORTAL_BACKEND_HOST');
  const staticSetting = env.PORTAL_SERVE_STATIC || 'true';
  if (!['true', 'false'].includes(staticSetting)) throw new Error('PORTAL_SERVE_STATIC must be true or false');
  const origin = new URL(env.PORTAL_ORIGIN || 'http://127.0.0.1:3000');
  if (origin.toString() !== `${origin.origin}/` || origin.username || origin.password) throw new Error('PORTAL_ORIGIN must be an origin without a path');
  if (mode === 'local' && (hostedEnvironment(env) || !['localhost', '127.0.0.1', '[::1]'].includes(origin.hostname))) {
    throw new Error('Local synthetic mode is not permitted on an Azure host or a non-loopback origin');
  }
  const host = env.HOST || '127.0.0.1';
  const localContainer = env.PORTAL_LOCAL_CONTAINER === 'true';
  if (mode === 'local' && host !== '127.0.0.1' && host !== '::1' && !localContainer) {
    throw new Error('Local mode must bind loopback unless explicitly running a loopback-published Docker container');
  }
  const port = Number(env.PORT || 3000);
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('Invalid PORT');
  const upstreams = Object.fromEntries(services.map(service => {
    const prefix = `PORTAL_${service.toUpperCase()}`;
    const value = env[`${prefix}_API_URL`] || (mode === 'local' && service === 'fnol' ? 'http://127.0.0.1:8000' : '');
    const token = env[`${prefix}_LOCAL_TOKEN`] || '';
    if (token && (mode !== 'local' || token.length < 32 || /[\r\n]/.test(token))) throw new Error('Local backend tokens require local mode and at least 32 characters');
    return [service, {
      url: value ? upstreamUrl(value, mode === 'local') : '',
      scope: env[`${prefix}_SCOPE`] || '', token,
    }];
  }));
  const secret = env.PORTAL_SESSION_SECRET || randomBytes(48).toString('base64url');
  const issuer = env.PORTAL_OIDC_ISSUER || '';
  const tenant = issuer.match(/^https:\/\/login\.microsoftonline\.com\/([a-f0-9-]{36})\/v2\.0$/i)?.[1];
  if (mode === 'oidc') {
    if (env.PORTAL_AUTH_APPROVED !== 'true') throw new Error('Hosted sign-in requires explicit authentication and compliance approval');
    if (origin.protocol !== 'https:' || !tenant) throw new Error('Hosted sign-in requires HTTPS and a tenant-specific Entra issuer');
    if (!env.PORTAL_OIDC_CLIENT_ID || !env.PORTAL_OIDC_CLIENT_SECRET || !env.PORTAL_SESSION_SECRET || secret.length < 32) {
      throw new Error('Hosted sign-in requires approved client credentials and a session secret of at least 32 characters');
    }
    if (!env.PORTAL_REDIS_URL?.startsWith('rediss://')) throw new Error('Hosted sessions require a TLS Redis session store');
    if (!upstreams.fnol.url && !upstreams.claims.url) throw new Error('Configure at least one reviewer API');
    for (const upstream of Object.values(upstreams)) {
      if (upstream.url && !/^api:\/\/[^\s]+\/[^\s]+$/.test(upstream.scope)) throw new Error('Each enabled API requires its approved delegated scope');
    }
  }
  return {
    mode, authBasePath, backendHost, serveStatic: staticSetting === 'true', origin: origin.origin, host, port, localContainer, upstreams, secret,
    issuer, tenant, clientId: env.PORTAL_OIDC_CLIENT_ID, clientSecret: env.PORTAL_OIDC_CLIENT_SECRET,
    redisUrl: env.PORTAL_REDIS_URL, sessionTtl: 30 * 60 * 1000,
  };
}