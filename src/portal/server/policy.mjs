const identifier = '[A-Za-z0-9][A-Za-z0-9._:-]{0,199}';
const casePath = `/cases/${identifier}`;
const runPath = `/claims/${identifier}/runs/${identifier}`;

const routes = {
  fnol: {
    GET: [
      '/health', '/cases', casePath,
      `${casePath}/(?:documents|messages|sessions|events|audit|handoff)`,
      `${casePath}/documents/${identifier}`,
      `${casePath}/messages/${identifier}/original`,
    ],
    POST: ['/fixtures/messages', `${casePath}/(?:decisions|retry)`],
  },
  claims: {
    GET: ['/health', '/runs', runPath, `${runPath}/(?:bundle|summary)`, `${runPath}/documents/${identifier}`],
    POST: [`${runPath}/(?:reviews|retry)`],
  },
  simulator: {
    GET: ['/health', '/simulator/scenarios', `/simulator/claims/${identifier}`],
    POST: ['/simulator/events'],
  },
};

export const services = Object.freeze(Object.keys(routes));

export function proxyTarget(method, rawUrl) {
  if (typeof rawUrl !== 'string' || rawUrl.length > 4096 || /[\\\u0000-\u0020\u007f]/.test(rawUrl)) return null;
  const [rawPath, ...queryParts] = rawUrl.split('?');
  if (queryParts.length > 1 || rawPath.includes('#')) return null;
  let parts;
  try {
    parts = rawPath.split('/').map(decodeURIComponent);
  } catch {
    return null;
  }
  if (parts[0] !== '' || parts[1] !== 'api' || !services.includes(parts[2])) return null;
  if (parts.slice(3).some(part => !new RegExp(`^${identifier}$`).test(part) || part === '.' || part === '..')) return null;
  const service = parts[2];
  const path = `/${parts.slice(3).join('/')}`;
  if (!(routes[service][method] ?? []).some(pattern => new RegExp(`^${pattern}$`).test(path))) return null;
  const query = new URLSearchParams(queryParts[0] ?? '');
  for (const [name, value] of query) {
    if (!['limit', 'after', 'status'].includes(name) || query.getAll(name).length !== 1) return null;
    if (name === 'limit' && (!/^\d{1,3}$/.test(value) || Number(value) < 1 || Number(value) > 100)) return null;
    if (name === 'after' && (value.length > 150 || /[\u0000-\u001f\u007f]/.test(value))) return null;
    if (name === 'status' && !/^[a-z_]{1,50}$/.test(value)) return null;
  }
  const encodedPath = `/${parts.slice(3).map(encodeURIComponent).join('/')}`;
  const search = query.toString();
  return {
    service, path, suffix: encodedPath + (search ? `?${search}` : ''),
    bodyLimit: service === 'fnol' && path === '/fixtures/messages' ? 42_000_000 : 512 * 1024,
  };
}

export function upstreamUrl(value, local = false) {
  const url = new URL(value);
  const localHosts = ['localhost', '127.0.0.1', '[::1]', 'host.docker.internal'];
  if (url.protocol !== 'https:' && !(local && url.protocol === 'http:' && localHosts.includes(url.hostname))) {
    throw new Error('Backend URLs require HTTPS; local HTTP is limited to loopback or the Docker host');
  }
  if (url.username || url.password || url.search || url.hash || /%|\\/.test(url.pathname)) {
    throw new Error('Backend URLs cannot contain credentials, query strings, fragments or encoded paths');
  }
  url.pathname = url.pathname.replace(/\/+$/, '');
  return url.toString().replace(/\/$/, '');
}

export function isLoopback(address) {
  return ['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(address);
}

export function hostedEnvironment(env) {
  return ['WEBSITE_SITE_NAME', 'WEBSITE_INSTANCE_ID', 'CONTAINER_APP_NAME', 'CONTAINER_APP_REVISION', 'IDENTITY_ENDPOINT']
    .some(name => Boolean(env[name]));
}

export function safeReturnPath(value) {
  return typeof value === 'string' && /^\/(?:fnol|claims)(?:\/[A-Za-z0-9_-]+)*$/.test(value) ? value : '/fnol';
}