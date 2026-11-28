import assert from 'node:assert/strict';
import { once } from 'node:events';
import { readFile } from 'node:fs/promises';
import { get } from 'node:http';
import test from 'node:test';
import { createPortal } from './app.mjs';
import { loadConfig } from './config.mjs';

async function fixture(t, options = {}) {
  const requests = [];
  const config = loadConfig({
    PORTAL_AUTH_MODE: 'local', PORTAL_ORIGIN: 'http://127.0.0.1:3000',
    PORTAL_CLAIMS_API_URL: 'http://127.0.0.1:8001',
    PORTAL_SIMULATOR_API_URL: 'http://127.0.0.1:8001',
    PORTAL_FNOL_LOCAL_TOKEN: 'synthetic-server-token-never-a-browser-token', ...options.env,
  });
  const app = createPortal(config, {
    identity: options.identity,
    fetchImpl: async (url, init) => {
      requests.push({ url, ...init });
      return options.upstream ? options.upstream(url, init) : new Response('{"items":[]}', { headers: { 'Content-Type': 'application/json' } });
    },
  });
  const server = app.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => {
    app.locals.sessionStore.stopInterval();
    server.closeAllConnections();
    server.close();
  });
  const base = `http://127.0.0.1:${server.address().port}`;
  config.origin = base;
  const session = await fetch(`${base}/api/session`, { headers: config.mode === 'oidc' ? { 'X-Forwarded-Proto': 'https' } : {} });
  let cookie = session.headers.get('set-cookie')?.split(';')[0];
  const info = await session.json();
  return {
    requests, info, config,
    get cookie() { return cookie; },
    rawHost(host, headers = {}) {
      return new Promise((resolve, reject) => {
        get(`${base}/api/session`, { headers: { ...headers, Host: host } }, response => {
          response.resume();
          resolve(response.statusCode);
        }).on('error', reject);
      });
    },
    async call(path, init = {}) {
      const result = await fetch(`${base}${path}`, { ...init, headers: {
        Cookie: cookie || '', ...(config.mode === 'oidc' ? { 'X-Forwarded-Proto': 'https' } : {}), ...init.headers,
      } });
      cookie = result.headers.get('set-cookie')?.split(';')[0] || cookie;
      return result;
    },
  };
}

test('default access is locked even if a browser supplies tokens or identity headers', async t => {
  const portal = await fixture(t, { env: {
    PORTAL_AUTH_MODE: 'locked', PORTAL_FNOL_LOCAL_TOKEN: '', PORTAL_CLAIMS_API_URL: '', PORTAL_SIMULATOR_API_URL: '',
  } });
  assert.equal(portal.info.authenticated, false);
  const response = await portal.call('/api/fnol/cases', { headers: { Authorization: 'Bearer forged', 'x-ms-client-principal': 'forged' } });
  assert.equal(response.status, 503);
  assert.equal(portal.requests.length, 0);
});

test('session metadata never returns backend credentials or backend URLs', async t => {
  const portal = await fixture(t);
  assert.equal(portal.info.reviewer.id, 'local-synthetic-reviewer');
  assert.ok(portal.info.csrf);
  assert.ok(portal.info.services.fnol.enabled);
  assert.ok(!JSON.stringify(portal.info).includes(portal.config.upstreams.fnol.token));
  assert.ok(!JSON.stringify(portal.info).includes('8000'));
});

test('the proxy uses only server credentials and a fixed upstream', async t => {
  const portal = await fixture(t);
  assert.equal((await portal.call('/api/fnol/cases?limit=5', { headers: {
    Authorization: 'Bearer browser-token', 'x-ms-client-principal': 'forged', 'x-forwarded-host': 'evil.test',
  } })).status, 200);
  assert.equal(portal.requests[0].url, 'http://127.0.0.1:8000/cases?limit=5');
  assert.equal(portal.requests[0].headers.Authorization, `Bearer ${portal.config.upstreams.fnol.token}`);
  assert.equal(portal.requests[0].headers['x-ms-client-principal'], undefined);
  assert.equal(portal.requests[0].headers.Cookie, undefined);
  assert.equal((await portal.call('/api/claims/claim-updates', { method: 'POST' })).status, 404);
});

test('commands require a same-origin session and CSRF token and retain their exact bytes', async t => {
  const portal = await fixture(t);
  const body = JSON.stringify({ event_id: 'command-123', expected_version: 7, note: 'Checked synthetic evidence' });
  const init = { method: 'POST', body, headers: { 'Content-Type': 'application/json' } };
  assert.equal((await portal.call('/api/fnol/cases/case-1/decisions', init)).status, 403);
  init.headers = { ...init.headers, Origin: 'https://evil.test', 'X-CSRF-Token': portal.info.csrf };
  assert.equal((await portal.call('/api/fnol/cases/case-1/decisions', init)).status, 403);
  init.headers.Origin = portal.config.origin;
  assert.equal((await portal.call('/api/fnol/cases/case-1/decisions', init)).status, 200);
  assert.equal(portal.requests.length, 1);
  assert.equal(portal.requests[0].body.toString(), body);
  assert.equal(await portal.rawHost('evil.test'), 403);
});

test('backend stale-version errors and downloads are preserved without cookies or redirects', async t => {
  const bytes = new Uint8Array([0, 1, 128, 255]);
  const portal = await fixture(t, { upstream: url => url.endsWith('/handoff')
    ? new Response(bytes, { headers: { 'Content-Type': 'application/octet-stream', 'Content-Disposition': 'attachment; filename="bundle.bin"', 'Set-Cookie': 'backend-secret=hidden' } })
    : new Response('{"code":"stale_version","detail":"Reload the case"}', { status: 412, headers: { 'Content-Type': 'application/json' } }),
  });
  const stale = await portal.call('/api/fnol/cases');
  assert.equal(stale.status, 412);
  assert.equal((await stale.json()).code, 'stale_version');
  const download = await portal.call('/api/fnol/cases/case-1/handoff');
  assert.deepEqual(new Uint8Array(await download.arrayBuffer()), bytes);
  assert.equal(download.headers.get('content-disposition'), 'attachment; filename="bundle.bin"');
  assert.ok(!String(download.headers.get('set-cookie')).includes('backend-secret'));
  assert.equal(download.headers.get('cache-control'), 'no-store');
});

test('upstream redirects are not followed and network errors do not reveal configuration', async t => {
  const portal = await fixture(t, { upstream: () => new Response(null, { status: 302, headers: { Location: 'https://evil.test' } }) });
  assert.equal((await portal.call('/api/fnol/cases')).status, 502);
  assert.equal(portal.requests[0].redirect, 'manual');
  const failed = await fixture(t, { upstream: () => { throw new Error('private-service-url sensitive-token'); } });
  const result = await failed.call('/api/fnol/cases');
  assert.equal(result.status, 502);
  assert.ok(!(await result.text()).includes('sensitive-token'));
});

test('ordinary commands are bounded and non-JSON mutation requests are rejected', async t => {
  const portal = await fixture(t);
  const headers = { Origin: portal.config.origin, 'X-CSRF-Token': portal.info.csrf, 'Content-Type': 'application/json' };
  const result = await portal.call('/api/simulator/simulator/events', { method: 'POST', headers, body: 'x'.repeat(512 * 1024 + 1) });
  assert.equal(result.status, 413);
  headers['Content-Type'] = 'text/plain';
  assert.equal((await portal.call('/api/simulator/simulator/events', { method: 'POST', headers, body: '{}' })).status, 415);
  assert.equal(portal.requests.length, 0);
});

test('configuration prevents cloud-local mode, unapproved OIDC and public HTTP upstreams', () => {
  assert.throws(() => loadConfig({ PORTAL_AUTH_MODE: 'local', CONTAINER_APP_NAME: 'portal' }));
  assert.throws(() => loadConfig({ PORTAL_AUTH_MODE: 'local', HOST: '0.0.0.0' }));
  assert.throws(() => loadConfig({ PORTAL_AUTH_BASE_PATH: '//outside.example.invalid/auth' }), /AUTH_BASE_PATH/);
  assert.throws(() => loadConfig({ PORTAL_BACKEND_HOST: 'backend.example.invalid/path' }), /BACKEND_HOST/);
  assert.throws(() => loadConfig({ PORTAL_SERVE_STATIC: 'yes' }), /SERVE_STATIC/);
  assert.throws(() => loadConfig({ PORTAL_AUTH_MODE: 'oidc' }), /approval/);
  assert.throws(() => loadConfig({ PORTAL_FNOL_API_URL: 'http://public.example.test' }));
  assert.throws(() => loadConfig({ PORTAL_AUTH_MODE: 'oidc', PORTAL_AUTH_APPROVED: 'true' }), /HTTPS/);
});

const tenant = '00000000-0000-4000-8000-000000000001';
const hosted = {
  PORTAL_AUTH_MODE: 'oidc', PORTAL_AUTH_APPROVED: 'true', PORTAL_ORIGIN: 'https://portal.example.invalid',
  PORTAL_OIDC_ISSUER: `https://login.microsoftonline.com/${tenant}/v2.0`,
  PORTAL_OIDC_CLIENT_ID: 'offline-client', PORTAL_OIDC_CLIENT_SECRET: 'offline-fixture-not-a-credential',
  PORTAL_SESSION_SECRET: 'offline-session-test-secret-not-for-hosting', PORTAL_REDIS_URL: 'rediss://sessions.example.invalid',
  PORTAL_FNOL_API_URL: 'https://fnol.example.invalid', PORTAL_FNOL_SCOPE: 'api://fnol/access_as_user',
  PORTAL_CLAIMS_API_URL: 'https://claims.example.invalid', PORTAL_CLAIMS_SCOPE: 'api://claims/access_as_user',
  PORTAL_SIMULATOR_API_URL: '', PORTAL_FNOL_LOCAL_TOKEN: '',
};

function identityFixture(overrides = {}) {
  return {
    login: async (service, returnTo) => ({
      login: { service, returnTo, created: Date.now(), state: 'offline-state' }, url: 'https://login.example.invalid/authorize',
    }),
    exchange: async () => ({
      claims: { oid: 'reviewer-1', tid: tenant, name: 'Offline reviewer' },
      tokens: { access_token: 'offline-reviewer-access', refresh_token: 'offline-refresh', expires_in: 3600 },
    }),
    refresh: async () => ({ access_token: 'offline-refreshed-access', expires_in: 3600 }),
    logout: () => 'https://portal.example.invalid/', ...overrides,
  };
}

async function signIn(portal, path = '/auth/login?service=fnol&returnTo=/fnol') {
  const login = await portal.call(path, { redirect: 'manual' });
  assert.equal(login.status, 302);
  const before = portal.cookie;
  const result = await portal.call('/auth/callback?code=offline-code&state=offline-state', { redirect: 'manual' });
  return { before, result };
}

test('hosted sessions rotate after sign-in, isolate API scopes and never expose access tokens', async t => {
  const portal = await fixture(t, { env: hosted, identity: identityFixture() });
  assert.equal((await portal.call('/api/fnol/cases')).status, 401);
  const { before, result } = await signIn(portal, '/auth/login?service=fnol&returnTo=//evil.example.invalid');
  assert.equal(result.headers.get('location'), '/fnol');
  assert.notEqual(portal.cookie, before);
  assert.match(result.headers.get('set-cookie'), /HttpOnly/);
  assert.match(result.headers.get('set-cookie'), /Secure/);
  assert.match(result.headers.get('set-cookie'), /SameSite=Lax/);
  const metadata = await (await portal.call('/api/session')).json();
  assert.equal(metadata.reviewer.id, 'reviewer-1');
  assert.equal(metadata.services.fnol.authenticated, true);
  assert.equal(metadata.services.claims.authenticated, false);
  assert.ok(!JSON.stringify(metadata).includes('offline-reviewer-access'));
  assert.equal((await portal.call('/api/fnol/cases')).status, 200);
  assert.equal(portal.requests[0].headers.Authorization, 'Bearer offline-reviewer-access');
  assert.equal((await portal.call('/api/claims/runs')).status, 401);
  assert.equal(portal.requests.length, 1);
  assert.equal((await portal.call('/api/fnol/cases', { headers: { Cookie: before } })).status, 401);
});

test('an unexpected identity tenant never creates an authenticated reviewer session', async t => {
  const identity = identityFixture({ exchange: async () => ({
    claims: { oid: 'other-reviewer', tid: 'other-tenant' }, tokens: { access_token: 'wrong-tenant-access' },
  }) });
  const portal = await fixture(t, { env: hosted, identity });
  const { result } = await signIn(portal);
  assert.match(result.headers.get('location'), /sign_in_failed/);
  assert.equal((await (await portal.call('/api/session')).json()).authenticated, false);
  assert.equal((await portal.call('/api/fnol/cases')).status, 401);
  assert.equal(portal.requests.length, 0);
});

test('expired delegated access is refreshed server-side and failed refresh requires sign-in', async t => {
  const exchange = async () => ({
    claims: { oid: 'reviewer-1', tid: tenant },
    tokens: { access_token: 'expired-access', refresh_token: 'offline-refresh', expires_in: 1 },
  });
  const portal = await fixture(t, { env: hosted, identity: identityFixture({ exchange }) });
  await signIn(portal);
  assert.equal((await portal.call('/api/fnol/cases')).status, 200);
  assert.equal(portal.requests[0].headers.Authorization, 'Bearer offline-refreshed-access');
  const failed = await fixture(t, { env: hosted, identity: identityFixture({ exchange, refresh: async () => { throw new Error('Rejected'); } }) });
  await signIn(failed);
  assert.equal((await failed.call('/api/fnol/cases')).status, 401);
  assert.equal((await (await failed.call('/api/session')).json()).services.fnol.authenticated, false);
  assert.equal(failed.requests.length, 0);
});

test('logout requires CSRF and destroys the authenticated server session', async t => {
  const portal = await fixture(t, { env: hosted, identity: identityFixture() });
  await signIn(portal);
  const metadata = await (await portal.call('/api/session')).json();
  assert.equal((await portal.call('/auth/logout', { method: 'POST' })).status, 403);
  const result = await portal.call('/auth/logout', { method: 'POST', headers: { Origin: portal.config.origin, 'X-CSRF-Token': metadata.csrf } });
  assert.equal(result.status, 200);
  assert.equal((await portal.call('/api/fnol/cases')).status, 401);
});

test('static hosting keeps sign-in, callback, session and logout under the linked API prefix', async t => {
  const portal = await fixture(t, {
    env: { ...hosted, PORTAL_AUTH_BASE_PATH: '/api/auth' }, identity: identityFixture(),
  });
  assert.equal(portal.info.loginUrl, '/api/auth/login');
  assert.equal(portal.info.logoutUrl, '/api/auth/logout');
  assert.equal(portal.info.services.claims.loginUrl, '/api/auth/login?service=claims');
  const denied = await portal.call('/api/fnol/cases');
  assert.equal((await denied.json()).loginUrl, '/api/auth/login');
  const login = await portal.call('/api/auth/login?service=fnol&returnTo=/fnol', { redirect: 'manual' });
  assert.equal(login.status, 302);
  const callback = await portal.call('/api/auth/callback?code=offline-code&state=offline-state', { redirect: 'manual' });
  assert.equal(callback.headers.get('location'), '/fnol');
  assert.equal((await portal.call('/api/fnol/cases')).status, 200);
  const metadata = await (await portal.call('/api/session')).json();
  assert.equal(metadata.authenticated, true);
  assert.equal((await portal.call('/api/auth/logout', { method: 'POST' })).status, 403);
  const logout = await portal.call(metadata.logoutUrl, {
    method: 'POST', headers: { Origin: portal.config.origin, 'X-CSRF-Token': metadata.csrf },
  });
  assert.equal(logout.status, 200);
  assert.equal((await portal.call('/api/fnol/cases')).status, 401);
});

test('static SPA routing excludes linked APIs and retains a same-origin content policy', async () => {
  const config = JSON.parse(await readFile(new URL('../public/staticwebapp.config.json', import.meta.url), 'utf8'));
  assert.equal(config.navigationFallback.rewrite, '/index.html');
  assert.ok(config.navigationFallback.exclude.includes('/api/*'));
  assert.ok(config.navigationFallback.exclude.includes('/assets/*'));
  assert.match(config.globalHeaders['Content-Security-Policy'], /connect-src 'self'/);
  assert.equal(config.globalHeaders['X-Frame-Options'], 'DENY');
});

test('a linked backend accepts only its explicit host and never an arbitrary forwarded host', async t => {
  const portal = await fixture(t, { env: { PORTAL_BACKEND_HOST: 'backend.example.invalid' } });
  assert.equal(await portal.rawHost('backend.example.invalid'), 200);
  assert.equal(await portal.rawHost('unconfigured.example.invalid'), 403);
  assert.equal(await portal.rawHost('unconfigured.example.invalid', {
    'X-Forwarded-Host': 'backend.example.invalid',
  }), 403);
});

test('the backend-only deployment never serves frontend routes or assets', async t => {
  const portal = await fixture(t, { env: { PORTAL_SERVE_STATIC: 'false' } });
  assert.equal((await portal.call('/fnol', { headers: { Accept: 'text/html' } })).status, 404);
  assert.equal((await portal.call('/assets/app.js')).status, 404);
  assert.equal((await portal.call('/api/session')).status, 200);
  assert.equal((await portal.call('/api/healthz')).status, 200);
});