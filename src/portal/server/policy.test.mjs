import assert from 'node:assert/strict';
import test from 'node:test';
import { hostedEnvironment, isLoopback, proxyTarget, safeReturnPath, upstreamUrl } from './policy.mjs';

test('only existing reviewer and simulator routes can be proxied', () => {
  assert.equal(proxyTarget('GET', '/api/fnol/cases?limit=50&after=case-1').service, 'fnol');
  assert.equal(proxyTarget('POST', '/api/fnol/cases/case-1/decisions').bodyLimit, 512 * 1024);
  assert.equal(proxyTarget('POST', '/api/fnol/fixtures/messages').bodyLimit, 42_000_000);
  assert.equal(proxyTarget('GET', '/api/claims/claims/CLM-1/runs/run-1/bundle').service, 'claims');
  assert.equal(proxyTarget('POST', '/api/simulator/simulator/events').service, 'simulator');
  for (const [method, path] of [
    ['POST', '/api/claims/claim-updates'], ['DELETE', '/api/fnol/cases/case-1'],
    ['GET', '/api/fnol/openapi.json'], ['POST', '/api/fnol/operations/poison/a/replay'],
    ['GET', '/api/unknown/health'], ['GET', '/api/claims/claims/CLM-1/runs/run-1/execute'],
  ]) assert.equal(proxyTarget(method, path), null);
});

test('path traversal, encoded separators and ambiguous queries are rejected before URL normalization', () => {
  for (const path of [
    '/api/fnol/cases/../health', '/api/fnol/cases/%2e%2e/health',
    '/api/fnol/cases/%252e%252e/health', '/api/fnol/cases/%2fhealth',
    '/api/fnol/cases/%5chealth', '/api/fnol/cases/%00', '/api/fnol/cases/%',
    '/api/fnol/cases//', '/api/fnol/cases?url=https://example.com',
    '/api/fnol/cases?limit=1&limit=2', '/api/fnol/cases?limit=0',
    '/api/fnol/cases?limit=101', '/api/fnol/cases?after=%00',
    '/api/fnol/cases?status=needs_review?other=1', '/api/fnol/cases#fragment',
  ]) assert.equal(proxyTarget('GET', path), null, path);
});

test('configured upstreams preserve an API prefix without accepting embedded credentials', () => {
  assert.equal(upstreamUrl('https://api.example.test/api/'), 'https://api.example.test/api');
  assert.equal(upstreamUrl('http://127.0.0.1:8000', true), 'http://127.0.0.1:8000');
  assert.equal(upstreamUrl('http://host.docker.internal:8000', true), 'http://host.docker.internal:8000');
  for (const value of [
    'http://api.example.test', 'https://user:password@api.example.test',
    'https://api.example.test?token=hidden', 'https://api.example.test/#fragment',
    'https://api.example.test/%2fadmin',
  ]) assert.throws(() => upstreamUrl(value));
  assert.throws(() => upstreamUrl('http://169.254.169.254', true));
});

test('local access uses the actual socket and is never enabled in an Azure host', () => {
  assert.equal(isLoopback('::ffff:127.0.0.1'), true);
  assert.equal(isLoopback('192.0.2.1'), false);
  assert.equal(isLoopback(undefined), false);
  assert.equal(hostedEnvironment({ CONTAINER_APP_NAME: 'portal' }), true);
  assert.equal(hostedEnvironment({ WEBSITE_SITE_NAME: 'fnol' }), true);
  assert.equal(hostedEnvironment({}), false);
  assert.equal(safeReturnPath('//example.test'), '/fnol');
  assert.equal(safeReturnPath('/claims'), '/claims');
});