import assert from 'node:assert/strict';
import test from 'node:test';
import { createCloudClient, ensureAppRole, functionPackageChunks, initializeSecrets, prepareIdentity, publishFunctions, roleIds, syntheticEvidencePayload, validateContext, verifyBuildSource, verifyImageReport } from './azd-cloud.mjs';

const subscription = '00000000-0000-4000-8000-000000000001';
const tenant = '00000000-0000-4000-8000-000000000002';
const user = '00000000-0000-4000-8000-000000000003';
const portal = '00000000-0000-4000-8000-000000000004';
const claims = '00000000-0000-4000-8000-000000000005';
const simulator = '00000000-0000-4000-8000-000000000006';
const resourcePrefix = `/subscriptions/${subscription}/resourceGroups/rg-test-claims/`;
const settings = {
  AZURE_SUBSCRIPTION_ID: subscription, AZURE_TENANT_ID: tenant, AZURE_ENV_NAME: 'test-claims',
  AZURE_RESOURCE_GROUP: 'rg-test-claims', CLAIMS_DESK_COST_APPROVED: 'true', CLAIMS_DESK_IDENTITY_APPROVED: 'true',
  PORTAL_KEY_VAULT_ID: `${resourcePrefix}providers/Microsoft.KeyVault/vaults/kv-test`,
  PORTAL_REDIS_ID: `${resourcePrefix}providers/Microsoft.Cache/redisEnterprise/redis-test`,
  PORTAL_REDIS_HOST_NAME: 'redis-test.swedencentral.redis.azure.net', PORTAL_URL: 'https://test-claims.azurestaticapps.net',
  PORTAL_APPLICATION_OBJECT_ID: portal, CLAIMS_API_SERVICE_PRINCIPAL_ID: claims, CLAIMS_SIMULATOR_PRINCIPAL_ID: simulator,
};

test('new environment context and explicit identity/cost approval are mandatory', () => {
  assert.doesNotThrow(() => validateContext(settings, true));
  assert.throws(() => validateContext({ ...settings, CLAIMS_DESK_COST_APPROVED: 'false' }), /cost/);
  assert.throws(() => validateContext({ ...settings, CLAIMS_DESK_IDENTITY_APPROVED: 'false' }, true), /approval/);
  assert.throws(() => validateContext({ ...settings, AZURE_RESOURCE_GROUP: 'existing-other-group' }), /dedicated/);
  assert.throws(() => validateContext({ ...settings, AZURE_ENV_NAME: "bad'env" }), /ENV_NAME/);
});

test('cloud requests keep credentials server-side and reject cross-origin links and redirects', async () => {
  const requests = [];
  const cloud = createCloudClient(settings, {
    tokenProvider: async () => 'offline-test-access-token',
    fetchImpl: async (target, options) => {
      requests.push({ target, options });
      return Response.json({ value: [] });
    },
  });
  await cloud.list('/v1.0/applications');
  assert.equal(requests[0].target.origin, 'https://graph.microsoft.com');
  assert.equal(requests[0].options.redirect, 'error');
  assert.equal(requests[0].options.headers.Authorization, 'Bearer offline-test-access-token');
  await assert.rejects(cloud.request('graph', 'GET', 'https://outside.invalid/token'), /boundary/);
  assert.equal(requests.length, 1);
});

test('Azure errors never echo request secrets or response error messages', async () => {
  const secret = 'offline-sensitive-test-value';
  const cloud = createCloudClient(settings, {
    tokenProvider: async () => secret,
    fetchImpl: async () => Response.json({ error: { code: 'Denied', message: secret } }, { status: 403 }),
  });
  await assert.rejects(cloud.request('arm', 'PUT', '/test', { secret }), error => {
    assert.match(error.message, /HTTP 403 Denied/);
    assert.ok(!error.message.includes(secret));
    return true;
  });
});

test('app-role assignments are scoped to one resource and idempotent', async () => {
  const assigned = [];
  const cloud = {
    list: async () => assigned,
    request: async (service, method, endpoint, body) => { assigned.push(body); },
  };
  await ensureAppRole(cloud, user, claims, roleIds.reviewer);
  await ensureAppRole(cloud, user, claims, roleIds.reviewer);
  assert.deepEqual(assigned, [{ principalId: user, resourceId: claims, appRoleId: roleIds.reviewer }]);
  await assert.rejects(ensureAppRole(cloud, user, claims, roleIds.reviewer, 'unapproved'), /kind/);
});

test('unapproved identity setup makes no Azure calls', async () => {
  let calls = 0;
  const cloud = { request: async () => { calls += 1; } };
  await assert.rejects(prepareIdentity({ ...settings, CLAIMS_DESK_IDENTITY_APPROVED: 'false' }, cloud), /approval/);
  assert.equal(calls, 0);
});

test('private portal credentials go only to its vault, never azd environment state', async () => {
  const requests = [];
  const saved = [];
  const cloud = {
    list: async () => [],
    request: async (service, method, endpoint, body) => {
      requests.push({ service, method, endpoint, body });
      if (endpoint.endsWith('/addPassword')) return { secretText: 'offline-client-secret' };
      if (endpoint.includes('/listKeys?')) return { primaryKey: 'offline-redis-key' };
      return {};
    },
  };
  await initializeSecrets({ ...settings }, cloud, (values, name, value) => saved.push({ name, value }));
  assert.deepEqual(saved, [{ name: 'PORTAL_SECRETS_READY', value: 'true' }]);
  const writes = requests.filter(item => item.service === 'arm' && item.method === 'PUT');
  assert.equal(writes.length, 3);
  assert.ok(writes.every(item => item.endpoint.startsWith(`${settings.PORTAL_KEY_VAULT_ID}/secrets/`)));
  const redis = writes.find(item => item.endpoint.includes('/portal-redis-url?'));
  assert.match(redis.body.properties.value, /^rediss:\/\/default:offline-redis-key@/);
  assert.ok(writes.every(item => item.body.properties.attributes.exp > Date.now() / 1000));
  const redirect = requests.find(item => item.method === 'PATCH');
  assert.deepEqual(redirect.body.web.redirectUris, ['https://test-claims.azurestaticapps.net/api/auth/callback']);
});

test('existing initialized secrets are not rotated and out-of-scope resources are refused', async () => {
  const requests = [];
  const cloud = {
    list: async () => [{ resourceId: claims, appRoleId: roleIds.ingest }],
    request: async (service, method, endpoint) => { requests.push(endpoint); return {}; },
  };
  await initializeSecrets({ ...settings, PORTAL_SECRETS_READY: 'true' }, cloud);
  assert.equal(requests.length, 1);
  assert.ok(!requests.some(endpoint => endpoint.includes('addPassword') || endpoint.includes('listKeys')));
  await assert.rejects(initializeSecrets({ ...settings, PORTAL_KEY_VAULT_ID: '/another-environment' }, cloud), /outside/);
});

test('only the hash-verified checked-in synthetic catalog is staged for private upload', async () => {
  const payload = JSON.parse(Buffer.from(await syntheticEvidencePayload(), 'base64').toString());
  assert.equal(payload.synthetic_only, true);
  assert.deepEqual(payload.files.map(file => file.name).sort(), [
    'claims/DEMO-MOTOR-001/follow-up-v2.txt', 'claims/DEMO-MOTOR-001/loss-report-v1.txt', 'scenarios.json',
  ]);
  assert.ok(payload.files.every(file => /^[a-f0-9]{64}$/.test(file.sha256)));
  assert.ok(!JSON.stringify(payload).includes('Malware Scanning scan result'));
});

test('Function package chunks are bounded and never retain stale tail values', () => {
  const packages = { backend: Buffer.from('backend'), claimsintake: Buffer.from('intake'), claimssimulator: Buffer.from('simulator') };
  const chunks = functionPackageChunks(packages);
  assert.equal(chunks.length, 32);
  assert.ok(chunks.every(chunk => chunk.length <= 16000));
  const payload = JSON.parse(Buffer.from(chunks.join(''), 'base64').toString());
  assert.equal(Buffer.from(payload.backend.content, 'base64').toString(), 'backend');
  assert.equal(payload.backend.sha256.length, 64);
  assert.ok(chunks.slice(1).every(chunk => chunk === ''));
  assert.throws(() => functionPackageChunks({ backend: Buffer.from('missing other services') }), /approved/);
});

test('private Function publishing waits for a successful owned job and records only its fingerprint', async () => {
  const job = `${resourcePrefix}providers/Microsoft.App/jobs/private-publisher`;
  const requests = [];
  const saved = [];
  const values = { ...settings, FUNCTION_PUBLISH_JOB_RESOURCE_ID: job, FUNCTION_PACKAGE_CHUNK_0: 'offline-source-payload' };
  const cloud = { request: async (service, method, endpoint) => {
    requests.push({ service, method, endpoint });
    return method === 'POST' ? { id: `${job}/executions/test-run` } : { properties: { status: 'Succeeded' } };
  } };
  await publishFunctions(values, cloud, (values, name, value) => saved.push({ name, value }));
  assert.equal(requests.length, 2);
  assert.equal(saved[0].name, 'FUNCTION_PUBLISHED_FINGERPRINT');
  assert.match(saved[0].value, /^[a-f0-9]{64}$/);
  values.FUNCTION_PUBLISHED_FINGERPRINT = saved[0].value;
  await publishFunctions(values, cloud);
  assert.equal(requests.length, 2);
  await assert.rejects(publishFunctions({ ...values, FUNCTION_PUBLISH_JOB_RESOURCE_ID: '/another-group' }, cloud), /scoped/);
});

test('provisioning is blocked when an image differs from its clean scan or has high/critical findings', () => {
  const report = { Metadata: { ImageID: 'sha256:validated-image' }, Results: [{ Vulnerabilities: [] }] };
  assert.doesNotThrow(() => verifyImageReport(report, 'sha256:validated-image'));
  assert.throws(() => verifyImageReport(report, 'sha256:unscanned-image'), /changed after scanning/);
  for (const severity of ['HIGH', 'CRITICAL']) {
    const unsafe = { ...report, Results: [{ Vulnerabilities: [{ Severity: severity }] }] };
    assert.throws(() => verifyImageReport(unsafe, 'sha256:validated-image'), /provisioning is blocked/);
  }
});

test('preup reuses reviewed images only when every build-source fingerprint still matches', () => {
  const built = { CLAIMS_DESK_BUILD_SOURCE_FINGERPRINT: 'reviewed-build-sources' };
  assert.doesNotThrow(() => verifyBuildSource(built, 'reviewed-build-sources'));
  assert.throws(() => verifyBuildSource(built, 'changed-sources'), /explicit image build and rescan/);
  assert.throws(() => verifyBuildSource({}, 'reviewed-build-sources'), /explicit image build and rescan/);
});