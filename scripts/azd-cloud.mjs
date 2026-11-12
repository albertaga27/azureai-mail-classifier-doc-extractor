import { createHash, randomBytes, randomUUID } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { mkdir, readFile, readdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const guid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
export const roleIds = {
  reviewer: 'db870727-3698-4690-9ba7-4e8d78ba1c72',
  ingest: 'e2d09cf5-0195-4790-ac05-2f03fdd14eef',
  simulator: '0cd7a084-2b0f-40f7-862f-74c144fb3bce',
};

function command(executable, args, { capture = false, environment = process.env } = {}) {
  const result = spawnSync(executable, args, {
    cwd: root, env: environment, encoding: 'utf8',
    stdio: capture ? ['ignore', 'pipe', 'pipe'] : ['ignore', 'inherit', 'inherit'],
    maxBuffer: 8 * 1024 * 1024,
  });
  if (result.status !== 0) throw new Error(`${path.basename(executable)} ${args[0]} failed; sensitive command output withheld`);
  return result.stdout?.trim() || '';
}

function environmentValues() {
  const output = command('azd', ['env', 'get-values', '--output', 'json'], { capture: true });
  try { return { ...process.env, ...JSON.parse(output) }; }
  catch { throw new Error('Cannot read azd environment JSON; output withheld'); }
}

function saveValue(settings, name, value) {
  command('azd', ['env', 'set', name, String(value)], { capture: true });
  settings[name] = String(value);
}

export function validateContext(settings, identityChanges = false) {
  for (const name of ['AZURE_SUBSCRIPTION_ID', 'AZURE_TENANT_ID']) {
    if (!guid.test(settings[name] || '')) throw new Error(`${name} must be a valid identifier`);
  }
  if (!/^[a-z0-9][a-z0-9-]{2,49}$/.test(settings.AZURE_ENV_NAME || '')) throw new Error('Invalid AZURE_ENV_NAME');
  if (settings.AZURE_RESOURCE_GROUP !== `rg-${settings.AZURE_ENV_NAME}`) throw new Error('Use a new dedicated rg-<environment> resource group');
  if (settings.CLAIMS_DESK_COST_APPROVED !== 'true') throw new Error('Approve the standing deployment cost before running the full workflow');
  if (identityChanges && settings.CLAIMS_DESK_IDENTITY_APPROVED !== 'true') throw new Error('Explicit approval is required for environment-scoped Entra setup');
}

export function createCloudClient(settings, { fetchImpl = fetch, tokenProvider } = {}) {
  const tokens = new Map();
  const origins = { graph: 'https://graph.microsoft.com', arm: 'https://management.azure.com' };
  async function request(service, method, relative, body) {
    const origin = origins[service];
    if (!origin) throw new Error('Unknown Azure API');
    const target = new URL(relative, origin);
    if (target.origin !== origin || !['https:'].includes(target.protocol)) throw new Error('Azure API URL is outside the configured boundary');
    if (!tokens.has(service)) {
      const token = tokenProvider ? await tokenProvider(service) : command('azd', [
        'auth', 'token', '--tenant-id', settings.AZURE_TENANT_ID, '--scope', `${origin}/.default`,
      ], { capture: true });
      if (!token || /[\r\n]/.test(token)) throw new Error('Azure token format is invalid; output withheld');
      tokens.set(service, token);
    }
    const response = await fetchImpl(target, {
      method, redirect: 'error', signal: AbortSignal.timeout(90_000),
      headers: { Authorization: `Bearer ${tokens.get(service)}`, 'Content-Type': 'application/json' },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    let payload;
    try { payload = response.status === 204 ? {} : await response.json(); }
    catch { throw new Error(`${service} ${method} returned unreadable JSON (HTTP ${response.status}); output withheld`); }
    if (!response.ok) throw new Error(`${service} ${method} ${target.pathname}: HTTP ${response.status} ${payload.error?.code || 'request_failed'}`);
    return payload;
  }
  async function list(relative) {
    const values = [];
    let next = relative;
    while (next) {
      const result = await request('graph', 'GET', next);
      values.push(...(result.value || []));
      next = result['@odata.nextLink'];
    }
    return values;
  }
  return { request, list };
}

function query(collection, filter) {
  return `/v1.0/${collection}?${new URLSearchParams({ $filter: filter })}`;
}

async function application(cloud, name, marker, properties) {
  const matches = await cloud.list(query('applications', `displayName eq '${name}'`));
  if (matches.length > 1 || (matches[0] && !matches[0].tags?.includes(marker))) {
    throw new Error(`Refusing to reuse an unowned or ambiguous application named ${name}`);
  }
  return matches[0] || cloud.request('graph', 'POST', '/v1.0/applications', {
    displayName: name, signInAudience: 'AzureADMyOrg', tags: [marker], ...properties,
  });
}

async function servicePrincipal(cloud, appId) {
  const matches = await cloud.list(query('servicePrincipals', `appId eq '${appId}'`));
  const principal = matches[0] || await cloud.request('graph', 'POST', '/v1.0/servicePrincipals', { appId });
  if (!principal.appRoleAssignmentRequired) await cloud.request('graph', 'PATCH', `/v1.0/servicePrincipals/${principal.id}`, { appRoleAssignmentRequired: true });
  return principal;
}

export async function ensureAppRole(cloud, principalId, resourceId, appRoleId, kind = 'users') {
  if (![principalId, resourceId, appRoleId].every(value => guid.test(value))) throw new Error('Invalid app-role assignment identifier');
  if (!['users', 'servicePrincipals'].includes(kind)) throw new Error('Invalid app-role principal kind');
  const endpoint = `/v1.0/${kind}/${principalId}/appRoleAssignments`;
  const existing = await cloud.list(endpoint);
  if (!existing.some(item => item.resourceId === resourceId && item.appRoleId === appRoleId)) {
    await cloud.request('graph', 'POST', endpoint, { principalId, resourceId, appRoleId });
  }
}

export async function prepareIdentity(settings, cloud, persist = saveValue) {
  validateContext(settings, true);
  const currentUser = await cloud.request('graph', 'GET', '/v1.0/me?$select=id');
  const marker = `claims-desk:${settings.AZURE_ENV_NAME}`;
  const scope = () => ({
    id: randomUUID(), value: 'access_as_user', type: 'Admin', isEnabled: true,
    adminConsentDisplayName: 'Review synthetic claims in this environment',
    adminConsentDescription: 'Allow the approved portal to call this environment API as its signed-in reviewer.',
  });
  const reviewer = { id: roleIds.reviewer, value: 'Claims.Reviewer', displayName: 'Claims reviewer', description: 'Review synthetic claims in this environment.', allowedMemberTypes: ['User'], isEnabled: true };
  const fnol = await application(cloud, `${settings.AZURE_ENV_NAME}-fnol-api`, marker, {
    api: { requestedAccessTokenVersion: 2, oauth2PermissionScopes: [scope()] }, appRoles: [reviewer],
  });
  const claims = await application(cloud, `${settings.AZURE_ENV_NAME}-claims-api`, marker, {
    api: { requestedAccessTokenVersion: 2, oauth2PermissionScopes: [scope()] },
    appRoles: [reviewer,
      { id: roleIds.ingest, value: 'Claims.Ingest', displayName: 'Claims ingest', description: 'Accept synthetic claim updates.', allowedMemberTypes: ['Application'], isEnabled: true },
      { id: roleIds.simulator, value: 'Claims.Simulator', displayName: 'Synthetic simulator', description: 'Emit synthetic claim scenarios.', allowedMemberTypes: ['User'], isEnabled: true },
    ],
  });
  for (const api of [fnol, claims]) {
    await cloud.request('graph', 'PATCH', `/v1.0/applications/${api.id}`, { identifierUris: [`api://${api.appId}`] });
  }
  const portal = await application(cloud, `${settings.AZURE_ENV_NAME}-portal`, marker, { web: { redirectUris: [] } });
  await cloud.request('graph', 'PATCH', `/v1.0/applications/${portal.id}`, {
    requiredResourceAccess: [fnol, claims].map(api => ({
      resourceAppId: api.appId,
      resourceAccess: [{ id: api.api.oauth2PermissionScopes.find(item => item.value === 'access_as_user').id, type: 'Scope' }],
    })),
  });
  const [fnolPrincipal, claimsPrincipal, portalPrincipal] = await Promise.all(
    [fnol, claims, portal].map(app => servicePrincipal(cloud, app.appId)),
  );
  for (const principal of [fnolPrincipal, claimsPrincipal]) {
    const existing = await cloud.list(query('oauth2PermissionGrants', `clientId eq '${portalPrincipal.id}' and resourceId eq '${principal.id}'`));
    if (!existing.some(item => item.consentType === 'AllPrincipals' && item.scope.split(' ').includes('access_as_user'))) {
      await cloud.request('graph', 'POST', '/v1.0/oauth2PermissionGrants', {
        clientId: portalPrincipal.id, resourceId: principal.id, consentType: 'AllPrincipals', scope: 'access_as_user',
      });
    }
    await ensureAppRole(cloud, currentUser.id, principal.id, roleIds.reviewer);
  }
  await ensureAppRole(cloud, currentUser.id, claimsPrincipal.id, roleIds.simulator);
  await ensureAppRole(cloud, currentUser.id, portalPrincipal.id, '00000000-0000-0000-0000-000000000000');
  const values = {
    EMAIL_INTAKE_API_CLIENT_ID: fnol.appId, EMAIL_INTAKE_REVIEW_CLIENT_ID: portal.appId,
    CLAIMS_API_CLIENT_ID: claims.appId, CLAIMS_API_SERVICE_PRINCIPAL_ID: claimsPrincipal.id,
    PORTAL_OIDC_CLIENT_ID: portal.appId, PORTAL_APPLICATION_OBJECT_ID: portal.id,
    CLAIMS_DESK_REVIEWER_OBJECT_ID: currentUser.id,
  };
  for (const [name, value] of Object.entries(values)) persist(settings, name, value);
  return values;
}

export async function initializeSecrets(settings, cloud, persist = saveValue) {
  validateContext(settings, true);
  const resourcePrefix = `/subscriptions/${settings.AZURE_SUBSCRIPTION_ID}/resourceGroups/${settings.AZURE_RESOURCE_GROUP}/`;
  for (const name of ['PORTAL_KEY_VAULT_ID', 'PORTAL_REDIS_ID']) {
    if (!settings[name]?.startsWith(resourcePrefix)) throw new Error(`${name} is outside this environment resource group`);
  }
  const origin = new URL(settings.PORTAL_URL);
  if (origin.protocol !== 'https:' || !origin.hostname.endsWith('.azurestaticapps.net') || origin.pathname !== '/') throw new Error('Invalid static portal origin');
  if (!guid.test(settings.PORTAL_APPLICATION_OBJECT_ID || '')) throw new Error('Missing approved portal application');
  await cloud.request('graph', 'PATCH', `/v1.0/applications/${settings.PORTAL_APPLICATION_OBJECT_ID}`, {
    web: { redirectUris: [`${origin.origin}/api/auth/callback`], logoutUrl: origin.origin },
  });
  await ensureAppRole(cloud, settings.CLAIMS_SIMULATOR_PRINCIPAL_ID, settings.CLAIMS_API_SERVICE_PRINCIPAL_ID, roleIds.ingest, 'servicePrincipals');
  if (settings.PORTAL_SECRETS_READY === 'true') return;
  const expiration = new Date(Date.now() + 90 * 86400_000);
  const credential = await cloud.request('graph', 'POST', `/v1.0/applications/${settings.PORTAL_APPLICATION_OBJECT_ID}/addPassword`, {
    passwordCredential: { displayName: `portal-${settings.AZURE_ENV_NAME}`, endDateTime: expiration.toISOString() },
  });
  const redisKeys = await cloud.request('arm', 'POST', `${settings.PORTAL_REDIS_ID}/databases/default/listKeys?api-version=2025-07-01`);
  if (!credential.secretText || !redisKeys.primaryKey) throw new Error('Portal credential initialization returned no secret; output withheld');
  const redis = new URL(`rediss://${settings.PORTAL_REDIS_HOST_NAME}:10000`);
  if (!redis.hostname.endsWith('.redis.azure.net')) throw new Error('Invalid managed Redis hostname');
  redis.username = 'default';
  redis.password = redisKeys.primaryKey;
  const values = {
    'portal-oidc-secret': credential.secretText,
    'portal-session-secret': randomBytes(48).toString('base64url'),
    'portal-redis-url': redis.toString(),
  };
  for (const [name, value] of Object.entries(values)) {
    await cloud.request('arm', 'PUT', `${settings.PORTAL_KEY_VAULT_ID}/secrets/${name}?api-version=2026-05-15`, {
      properties: { value, attributes: { enabled: true, exp: Math.floor(expiration.getTime() / 1000) } },
    });
  }
  persist(settings, 'PORTAL_SECRETS_READY', 'true');
}

function localImages(settings) {
  return {
    claimsengine: `claims-desk/engine:${settings.AZURE_ENV_NAME}`,
    portalapi: `claims-desk/portal-api:${settings.AZURE_ENV_NAME}`,
  };
}

export async function syntheticEvidencePayload() {
  const directory = path.join(root, 'tests/fixtures/claim-evidence');
  const catalog = await readFile(path.join(directory, 'scenarios.json'));
  const definitions = new Map([['scenarios.json', 'application/json']]);
  for (const update of Object.values(JSON.parse(catalog))) {
    if (update.synthetic !== true || update.source !== 'simulator') throw new Error('Only the synthetic simulator catalog may be uploaded');
    for (const document of update.documents) {
      if (!/^claims\/DEMO-[A-Z0-9-]+\/[a-z0-9-]+\.txt$/.test(document.blob_name)) throw new Error('Invalid synthetic fixture path');
      const content = await readFile(path.join(directory, document.blob_name));
      if (createHash('sha256').update(content).digest('hex') !== document.sha256) throw new Error('Synthetic fixture hash differs from its catalog');
      definitions.set(document.blob_name, document.content_type);
    }
  }
  const files = [];
  for (const [name, contentType] of definitions) {
    const content = await readFile(path.join(directory, name));
    files.push({ name, content: content.toString('base64'), sha256: createHash('sha256').update(content).digest('hex'), content_type: contentType });
  }
  return Buffer.from(JSON.stringify({ synthetic_only: true, files })).toString('base64');
}

export function functionPackageChunks(packages) {
  const services = ['backend', 'claimsintake', 'claimssimulator'];
  if (Object.keys(packages).sort().join(',') !== services.join(',')) throw new Error('Exactly the approved Function source packages are required');
  const payload = Object.fromEntries(services.map(service => [service, {
    content: packages[service].toString('base64'), sha256: createHash('sha256').update(packages[service]).digest('hex'),
  }]));
  const encoded = Buffer.from(JSON.stringify(payload)).toString('base64');
  if (encoded.length > 32 * 16000) throw new Error('Function source packages exceed the bounded private-publisher payload limit');
  return Array.from({ length: 32 }, (_, index) => encoded.slice(index * 16000, (index + 1) * 16000));
}

async function packageFunctions(settings) {
  validateContext(settings);
  const directory = path.join(root, '.azure/packages');
  await mkdir(directory, { recursive: true });
  const packages = {};
  for (const service of ['backend', 'claimsintake', 'claimssimulator']) {
    const output = path.join(directory, `${service}.zip`);
    command('azd', ['package', service, '--output-path', output, '--no-prompt'], { capture: true });
    packages[service] = await readFile(output);
  }
  for (const [index, chunk] of functionPackageChunks(packages).entries()) saveValue(settings, `FUNCTION_PACKAGE_CHUNK_${index}`, chunk);
  console.log('Three source-only Function packages staged for the private publisher.');
}

export async function publishFunctions(settings, cloud, persist = saveValue) {
  validateContext(settings);
  const prefix = `/subscriptions/${settings.AZURE_SUBSCRIPTION_ID}/resourceGroups/${settings.AZURE_RESOURCE_GROUP}/providers/Microsoft.App/jobs/`;
  const job = settings.FUNCTION_PUBLISH_JOB_RESOURCE_ID;
  if (!job?.startsWith(prefix)) throw new Error('Missing environment-scoped private Function publisher');
  const chunks = Array.from({ length: 32 }, (_, index) => settings[`FUNCTION_PACKAGE_CHUNK_${index}`] || '').join('');
  if (!chunks) throw new Error('No verified Function source packages are staged');
  const fingerprint = createHash('sha256').update(chunks).digest('hex');
  if (settings.FUNCTION_PUBLISHED_FINGERPRINT === fingerprint) return;
  const execution = await cloud.request('arm', 'POST', `${job}/start?api-version=2026-07-01`);
  if (!execution.id?.startsWith(`${job}/executions/`)) throw new Error('Private publisher returned no environment-scoped execution');
  const deadline = Date.now() + 50 * 60_000;
  let previousStatus;
  while (Date.now() < deadline) {
    const result = await cloud.request('arm', 'GET', `${execution.id}?api-version=2026-07-01`);
    const status = result.properties?.status;
    if (status !== previousStatus) console.log(`Private Function publisher: ${status || 'starting'}`);
    previousStatus = status;
    if (status === 'Succeeded') {
      persist(settings, 'FUNCTION_PUBLISHED_FINGERPRINT', fingerprint);
      return;
    }
    if (['Failed', 'Stopped'].includes(status)) throw new Error('Private Function publisher did not succeed; inspect its protected job logs');
    await new Promise(resolve => setTimeout(resolve, 3000));
  }
  throw new Error('Private Function publisher exceeded its completion deadline');
}

async function buildSourceFingerprint() {
  const files = [
    'scripts/azd-cloud.mjs', 'src/claims/Dockerfile', 'src/claims/requirements.txt', 'src/claims/runtime-sources.json',
    'src/portal/Dockerfile', 'src/portal/package.json', 'src/portal/package-lock.json', 'src/portal/index.html', 'src/portal/tsconfig.json',
    ...['app', 'config', 'index', 'policy'].map(name => `src/portal/server/${name}.mjs`),
  ];
  async function collect(directory, pythonOnly = false) {
    for (const entry of await readdir(path.join(root, directory), { withFileTypes: true })) {
      if (entry.name === '__pycache__') continue;
      const relative = `${directory}/${entry.name}`;
      if (entry.isDirectory()) await collect(relative, pythonOnly);
      else if (entry.isFile() && (!pythonOnly || entry.name.endsWith('.py'))) files.push(relative);
    }
  }
  await collect('src/claims/claim_assessment', true);
  await collect('src/backend/common', true);
  await collect('src/portal/src');
  await collect('src/portal/public');
  const digest = createHash('sha256');
  for (const filename of files.sort()) digest.update(filename).update('\0').update(await readFile(path.join(root, filename))).update('\0');
  return digest.digest('hex');
}

export function verifyBuildSource(settings, fingerprint) {
  if (!fingerprint || settings.CLAIMS_DESK_BUILD_SOURCE_FINGERPRINT !== fingerprint) {
    throw new Error('Container build sources changed; run the explicit image build and rescan before provisioning');
  }
}

async function packageImages(settings) {
  validateContext(settings);
  const sourceFingerprint = await buildSourceFingerprint();
  const images = localImages(settings);
  const environment = { ...process.env, DOCKER_CONTEXT: settings.AZD_DOCKER_CONTEXT || process.env.DOCKER_CONTEXT || 'default' };
  const engineArgs = ['build', '--progress=plain', '--file', 'src/claims/Dockerfile', '--tag', images.claimsengine];
  const portalArgs = ['build', '--progress=plain', '--build-arg', 'PORTAL_PACKAGE_MODE=api', '--tag', images.portalapi];
  const specification = JSON.parse(await readFile(path.join(root, 'src/claims/runtime-sources.json'), 'utf8')).sqlite;
  if (!specification.url.startsWith('https://www.sqlite.org/') || !/^[a-f0-9]{64}$/.test(specification.sha3_256)) throw new Error('Invalid pinned SQLite runtime source');
  const runtimeSources = path.join(root, '.claims-data/runtime-sources');
  const sqliteArchive = path.join(runtimeSources, 'sqlite.tar.gz');
  await mkdir(runtimeSources, { recursive: true });
  let sqliteContent = existsSync(sqliteArchive) ? await readFile(sqliteArchive) : null;
  if (!sqliteContent || createHash('sha3-256').update(sqliteContent).digest('hex') !== specification.sha3_256) {
    const response = await fetch(specification.url, { signal: AbortSignal.timeout(90_000), redirect: 'error' });
    if (!response.ok) throw new Error('Cannot download the pinned SQLite runtime source over verified HTTPS');
    sqliteContent = Buffer.from(await response.arrayBuffer());
    if (createHash('sha3-256').update(sqliteContent).digest('hex') !== specification.sha3_256) throw new Error('SQLite runtime source checksum mismatch');
    await writeFile(sqliteArchive, sqliteContent);
  }
  engineArgs.push('--build-context', `claims-runtime-sources=${runtimeSources}`);
  if (settings.AZD_USE_HOST_PACKAGE_CACHE === 'true') {
    const cache = path.join(root, '.claims-data');
    const wheels = path.join(cache, 'wheelhouse');
    const npmCache = path.join(cache, 'portal-npm-cache');
    await mkdir(wheels, { recursive: true });
    const pip = path.join(cache, 'pip.pyz');
    const response = await fetch('https://bootstrap.pypa.io/pip/pip.pyz', { signal: AbortSignal.timeout(90_000), redirect: 'error' });
    if (!response.ok) throw new Error('Cannot download the pip bootstrap over verified HTTPS');
    await writeFile(pip, Buffer.from(await response.arrayBuffer()));
    const python = settings.CLAIMS_BUILD_PYTHON || path.join(root, 'src/claims/.venv/bin/python');
    if (!existsSync(python)) throw new Error('Set CLAIMS_BUILD_PYTHON to a Python 3.13 interpreter before preparing host caches');
    command(python, [pip, 'download', '--only-binary=:all:', '--dest', wheels, '-r', 'src/claims/requirements.txt']);
    command('npm', ['ci', '--prefix', 'src/portal', '--cache', npmCache, '--no-audit', '--no-fund']);
    engineArgs.push('--build-context', `claims-wheels=${wheels}`, '--build-arg', 'PIP_NO_INDEX=true');
    portalArgs.push('--build-context', `portal-npm-cache=${npmCache}`, '--build-arg', 'NPM_OFFLINE=true');
  }
  command('docker', [...engineArgs, '.'], { environment });
  command('docker', [...portalArgs, 'src/portal'], { environment });
  if (await buildSourceFingerprint() !== sourceFingerprint) throw new Error('Container sources changed during the build; rebuild and rescan before provisioning');
  saveValue(settings, 'CLAIMS_DESK_BUILD_SOURCE_FINGERPRINT', sourceFingerprint);
  saveValue(settings, 'CLAIMS_SEED_PAYLOAD', await syntheticEvidencePayload());
}

function publishImages(settings) {
  const images = localImages(settings);
  const environment = { ...process.env, DOCKER_CONTEXT: settings.AZD_DOCKER_CONTEXT || process.env.DOCKER_CONTEXT || 'default' };
  const ids = Object.values(images).map(image => command('docker', ['image', 'inspect', image, '--format', '{{.Id}}'], { capture: true, environment }));
  const fingerprint = createHash('sha256').update(ids.join('\n')).digest('hex');
  if (settings.CLAIMS_DESK_PUBLISHED_FINGERPRINT === fingerprint) return;
  for (const [service, image] of Object.entries(images)) command('azd', ['publish', service, '--from-package', image, '--no-prompt'], { environment });
  saveValue(settings, 'CLAIMS_DESK_PUBLISHED_FINGERPRINT', fingerprint);
}

export function verifyImageReport(report, imageId) {
  if (!imageId || report.Metadata?.ImageID !== imageId) throw new Error('Runtime image changed after scanning; rescan the exact image before provisioning');
  const findings = (report.Results || []).flatMap(result => result.Vulnerabilities || []);
  if (findings.some(item => ['HIGH', 'CRITICAL'].includes(item.Severity))) throw new Error('Runtime image has unresolved HIGH/CRITICAL findings; provisioning is blocked');
}

async function verifyRuntimeImages(settings) {
  const environment = { ...process.env, DOCKER_CONTEXT: settings.AZD_DOCKER_CONTEXT || process.env.DOCKER_CONTEXT || 'default' };
  const images = localImages(settings);
  for (const [service, filename] of [['claimsengine', 'claims-engine'], ['portalapi', 'portal-api']]) {
    const imageId = command('docker', ['image', 'inspect', images[service], '--format', '{{.Id}}'], { capture: true, environment });
    const report = JSON.parse(await readFile(path.join(root, `.azure/tools/security/${filename}-scan.json`), 'utf8'));
    verifyImageReport(report, imageId);
  }
  console.log('Both exact runtime image IDs match zero-HIGH/CRITICAL scan reports.');
}

async function main() {
  const settings = environmentValues();
  if (settings.CLAIMS_DESK_ENABLED === 'false') return;
  const phase = process.argv[2];
  if (phase === 'prepare') {
    verifyBuildSource(settings, await buildSourceFingerprint());
    await verifyRuntimeImages(settings);
  }
  if (phase === 'prepare' || phase === 'identity') {
    await prepareIdentity(settings, createCloudClient(settings));
    console.log('Environment-scoped reviewer authentication configured; no mailbox permissions requested.');
  }
  if (phase === 'images') await packageImages(settings);
  if (phase === 'check-images') await verifyRuntimeImages(settings);
  if (phase === 'prepare' || phase === 'packages') await packageFunctions(settings);
  if (phase === 'configure') {
    if (!settings.PORTAL_KEY_VAULT_ID || !settings.PORTAL_REDIS_ID || !settings.PORTAL_URL) {
      console.log('No provisioned portal outputs; private secret setup is not applicable.');
      return;
    }
    await initializeSecrets(settings, createCloudClient(settings));
    publishImages(settings);
    console.log('Private portal secret references and published service images are ready for reconciliation.');
  }
  if (phase === 'seed') {
    validateContext(settings);
    const prefix = `/subscriptions/${settings.AZURE_SUBSCRIPTION_ID}/resourceGroups/${settings.AZURE_RESOURCE_GROUP}/providers/Microsoft.App/jobs/`;
    if (!settings.CLAIMS_SEED_JOB_RESOURCE_ID?.startsWith(prefix)) throw new Error('Missing environment-scoped synthetic seed job');
    const result = await createCloudClient(settings).request('arm', 'POST', `${settings.CLAIMS_SEED_JOB_RESOURCE_ID}/start?api-version=2026-07-01`);
    if (result.id) saveValue(settings, 'CLAIMS_SEED_EXECUTION_ID', result.id);
    console.log('Private synthetic evidence upload started; malware-scan verdicts remain service-owned.');
  }
  if (phase === 'publish-functions') await publishFunctions(settings, createCloudClient(settings));
  if (!['prepare', 'identity', 'images', 'check-images', 'packages', 'configure', 'seed', 'publish-functions'].includes(phase)) throw new Error('Unknown deployment setup phase');
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch(error => { console.error(error.message); process.exitCode = 1; });
}