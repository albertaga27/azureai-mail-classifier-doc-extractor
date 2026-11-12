import { randomBytes, timingSafeEqual } from 'node:crypto';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { fileURLToPath } from 'node:url';
import express from 'express';
import session from 'express-session';
import helmet from 'helmet';
import createMemoryStore from 'memorystore';
import * as oidc from 'openid-client';
import { isLoopback, proxyTarget, safeReturnPath, services } from './policy.mjs';

const MemoryStore = createMemoryStore(session);
const cookieName = 'claims.portal';
const nonce = () => randomBytes(32).toString('base64url');
const save = request => new Promise((resolve, reject) => request.session.save(error => error ? reject(error) : resolve()));
const regenerate = request => new Promise((resolve, reject) => request.session.regenerate(error => error ? reject(error) : resolve()));

function equal(left, right) {
  return typeof left === 'string' && typeof right === 'string' && left.length === right.length
    && timingSafeEqual(Buffer.from(left), Buffer.from(right));
}

export async function createIdentity(config) {
  const client = await oidc.discovery(new URL(config.issuer), config.clientId, config.clientSecret);
  return {
    async login(service, returnTo) {
      const verifier = oidc.randomPKCECodeVerifier();
      const login = { service, returnTo, verifier, state: oidc.randomState(), nonce: oidc.randomNonce(), created: Date.now() };
      const url = oidc.buildAuthorizationUrl(client, {
        redirect_uri: `${config.origin}${config.authBasePath || '/auth'}/callback`,
        scope: `openid profile offline_access ${config.upstreams[service].scope}`,
        code_challenge: await oidc.calculatePKCECodeChallenge(verifier), code_challenge_method: 'S256',
        state: login.state, nonce: login.nonce,
      });
      return { login, url: url.toString() };
    },
    async exchange(url, login) {
      const tokens = await oidc.authorizationCodeGrant(client, new URL(url), {
        pkceCodeVerifier: login.verifier, expectedState: login.state, expectedNonce: login.nonce, idTokenExpected: true,
      });
      return { claims: tokens.claims(), tokens };
    },
    refresh(refreshToken) { return oidc.refreshTokenGrant(client, refreshToken); },
    logout() {
      const endpoint = client.serverMetadata().end_session_endpoint;
      if (!endpoint) return config.origin;
      const url = new URL(endpoint);
      url.searchParams.set('post_logout_redirect_uri', config.origin);
      return url.toString();
    },
  };
}

function tokenRecord(tokens, previous = {}) {
  if (!tokens.access_token) throw new Error('Missing delegated access token');
  return {
    accessToken: tokens.access_token, refreshToken: tokens.refresh_token || previous.refreshToken,
    expiresAt: Date.now() + Math.min(Number(tokens.expires_in) || 300, 86400) * 1000,
  };
}

export function createPortal(config, { identity, store, fetchImpl = fetch, staticRoot } = {}) {
  const app = express();
  const authBasePath = config.authBasePath || '/auth';
  app.disable('x-powered-by');
  if (config.mode === 'oidc') app.set('trust proxy', 1);
  app.use(helmet({
    contentSecurityPolicy: { directives: { defaultSrc: ["'self'"], scriptSrc: ["'self'"], styleSrc: ["'self'"], fontSrc: ["'self'"], imgSrc: ["'self'", 'blob:'], connectSrc: ["'self'"], objectSrc: ["'none'"], frameAncestors: ["'none'"], upgradeInsecureRequests: config.mode === 'oidc' ? [] : null } },
    strictTransportSecurity: config.mode === 'oidc' ? undefined : false,
    crossOriginEmbedderPolicy: false,
  }));
  app.get(['/healthz', '/api/healthz'], (request, response) => response.json({ service: 'claims-review-portal', mode: config.mode }));
  app.use((request, response, next) => {
    response.set('Cache-Control', 'no-store');
    const acceptedHosts = [new URL(config.origin).host, config.backendHost].filter(Boolean);
    if (!acceptedHosts.includes(request.headers.host)) return response.status(403).json({ code: 'invalid_host', detail: 'Use the configured portal address' });
    if (config.mode === 'local' && !isLoopback(request.socket.remoteAddress) && !config.localContainer) {
      return response.status(403).json({ code: 'loopback_required', detail: 'Synthetic preview accepts local connections only' });
    }
    next();
  });
  const sessionStore = store || new MemoryStore({ checkPeriod: 60_000, max: 1000 });
  app.locals.sessionStore = sessionStore;
  app.use(session({
    name: cookieName, secret: config.secret, store: sessionStore, resave: false, saveUninitialized: false, rolling: true,
    cookie: { httpOnly: true, secure: config.mode === 'oidc', sameSite: 'lax', maxAge: config.sessionTtl, path: '/' },
  }));
  app.use((request, response, next) => {
    if (config.mode === 'local') request.session.reviewer = { id: 'local-synthetic-reviewer', name: 'Synthetic reviewer' };
    next();
  });

  function authenticated(request, response, next) {
    if (config.mode === 'locked') return response.status(503).json({ code: 'portal_locked', detail: 'Hosted authentication has not been configured and approved' });
    if (!request.session.reviewer) return response.status(401).json({ code: 'sign_in_required', detail: 'Sign in to continue', loginUrl: `${authBasePath}/login` });
    next();
  }

  function csrf(request, response, next) {
    if (request.headers.origin !== config.origin || !equal(request.headers['x-csrf-token'], request.session.csrf)) {
      return response.status(403).json({ code: 'invalid_csrf', detail: 'Reload this page before submitting a change' });
    }
    next();
  }

  function hasToken(request, service) {
    return config.mode === 'local' || Object.keys(request.session.tokens || {}).some(name =>
      config.upstreams[name].scope === config.upstreams[service].scope);
  }

  app.get('/api/session', (request, response) => {
    if (request.session.reviewer) request.session.csrf ||= nonce();
    response.json({
      mode: config.mode, authenticated: Boolean(request.session.reviewer), reviewer: request.session.reviewer || null,
      csrf: request.session.reviewer ? request.session.csrf : null,
      loginUrl: `${authBasePath}/login`, logoutUrl: `${authBasePath}/logout`,
      services: Object.fromEntries(services.map(service => [service, {
        enabled: Boolean(config.upstreams[service].url), authenticated: Boolean(request.session.reviewer) && hasToken(request, service),
        loginUrl: `${authBasePath}/login?service=${service}`,
      }])),
    });
  });

  app.get(`${authBasePath}/login`, async (request, response) => {
    if (config.mode !== 'oidc' || !identity) return response.status(503).json({ code: 'sign_in_unavailable', detail: 'Hosted sign-in is not enabled' });
    const service = request.query.service || (config.upstreams.fnol.url ? 'fnol' : 'claims');
    if (!services.includes(service) || !config.upstreams[service].url) return response.status(400).json({ code: 'invalid_service' });
    const result = await identity.login(service, safeReturnPath(request.query.returnTo));
    request.session.login = result.login;
    await save(request);
    response.redirect(result.url);
  });

  app.get(`${authBasePath}/callback`, async (request, response) => {
    if (config.mode !== 'oidc' || !identity) return response.status(503).json({ code: 'sign_in_unavailable' });
    const login = request.session.login;
    delete request.session.login;
    if (!login || Date.now() - login.created > 10 * 60_000) return response.redirect('/?auth_error=expired');
    try {
      const { claims, tokens } = await identity.exchange(`${config.origin}${request.originalUrl}`, login);
      if (!claims || typeof claims.oid !== 'string' || claims.tid !== config.tenant) throw new Error('Unexpected reviewer tenant');
      const old = request.session;
      const previous = old.reviewer?.id === claims.oid && old.reviewer?.tenant === claims.tid ? old.tokens || {} : {};
      const nextToken = tokenRecord(tokens);
      await regenerate(request);
      request.session.reviewer = { id: claims.oid, tenant: claims.tid, name: String(claims.name || claims.preferred_username || 'Reviewer') };
      request.session.tokens = { ...previous, [login.service]: nextToken };
      request.session.csrf = nonce();
      await save(request);
      response.redirect(login.returnTo);
    } catch {
      await save(request);
      response.redirect('/?auth_error=sign_in_failed');
    }
  });

  app.post(`${authBasePath}/logout`, authenticated, csrf, (request, response, next) => {
    request.session.destroy(error => {
      if (error) return next(error);
      response.clearCookie(cookieName, { path: '/', httpOnly: true, secure: config.mode === 'oidc', sameSite: 'lax' });
      response.json({ redirect: identity?.logout() || '/' });
    });
  });

  app.use('/api', authenticated, async (request, response, next) => {
    const target = proxyTarget(request.method, request.originalUrl);
    if (!target) return response.status(404).json({ code: 'route_not_available', detail: 'This operation is not exposed by the portal' });
    const upstream = config.upstreams[target.service];
    if (!upstream.url) return response.status(503).json({ code: 'service_not_configured', detail: 'This workflow is not connected' });
    if (request.method === 'POST') {
      let accepted = false;
      csrf(request, response, () => { accepted = true; });
      if (!accepted) return;
      if (!request.is('application/json')) return response.status(415).json({ code: 'json_required' });
    }
    const proxy = async () => {
      let token = upstream.token;
      if (config.mode === 'oidc') {
        const owner = Object.keys(request.session.tokens || {}).find(name => config.upstreams[name].scope === upstream.scope);
        let record = request.session.tokens?.[owner];
        if (!record) return response.status(401).json({ code: 'sign_in_required', detail: 'Sign in for this workflow', loginUrl: `${authBasePath}/login?service=${target.service}` });
        if (record.expiresAt < Date.now() + 60_000) {
          try {
            if (!record.refreshToken) throw new Error('Session token expired');
            record = tokenRecord(await identity.refresh(record.refreshToken), record);
            request.session.tokens[owner] = record;
            await save(request);
          } catch {
            delete request.session.tokens[owner];
            await save(request);
            return response.status(401).json({ code: 'sign_in_required', detail: 'Your workflow session has expired', loginUrl: `${authBasePath}/login?service=${target.service}` });
          }
        }
        token = record.accessToken;
      }
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 30_000);
      response.once('close', () => controller.abort());
      try {
        const headers = { Accept: 'application/json, application/octet-stream, text/markdown' };
        if (token) headers.Authorization = `Bearer ${token}`;
        if (request.method === 'POST') headers['Content-Type'] = 'application/json';
        const result = await fetchImpl(`${upstream.url}${target.suffix}`, {
          method: request.method, headers, body: request.method === 'POST' ? request.body : undefined,
          redirect: 'manual', signal: controller.signal,
        });
        if (result.status >= 300 && result.status < 400) return response.status(502).json({ code: 'unexpected_backend_redirect', detail: 'The backend did not accept the authenticated API request' });
        response.status(result.status);
        for (const name of ['content-type', 'content-disposition']) {
          const value = result.headers.get(name);
          if (value) response.set(name, value);
        }
        response.set('X-Content-Type-Options', 'nosniff');
        if (result.body) await pipeline(Readable.fromWeb(result.body), response);
        else response.end();
      } catch {
        if (!response.headersSent && !response.destroyed) response.status(502).json({ code: 'backend_unavailable', detail: 'The workflow is unavailable. Try again shortly.' });
      } finally {
        clearTimeout(timeout);
      }
    };
    if (request.method !== 'POST') return proxy().catch(next);
    express.raw({ type: 'application/json', limit: target.bodyLimit, inflate: false })(request, response, error => {
      if (error) return next(error);
      proxy().catch(next);
    });
  });

  if (config.serveStatic !== false) {
    const root = staticRoot || fileURLToPath(new URL('../dist/', import.meta.url));
    app.use(express.static(root, { index: false, etag: false, dotfiles: 'deny' }));
    app.get('/{*path}', (request, response, next) => {
      if (!request.accepts('html') || request.path.startsWith('/api/') || request.path.startsWith('/auth/')) return response.status(404).end();
      response.sendFile('index.html', { root }, error => { if (error) next(error); });
    });
  }
  app.use((error, request, response, next) => {
    if (response.headersSent) return next(error);
    const status = error.type === 'entity.too.large' ? 413 : error.type === 'encoding.unsupported' ? 415 : 500;
    response.status(status).json({ code: status === 413 ? 'request_too_large' : 'portal_error', detail: status === 413 ? 'The submitted file or request exceeds the supported size' : 'The portal could not complete this request' });
  });
  return app;
}