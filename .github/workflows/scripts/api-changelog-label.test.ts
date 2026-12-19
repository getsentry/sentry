import assert from 'node:assert/strict';
import {mkdirSync, mkdtempSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {describe, it} from 'node:test';

import {syncApiChangelogLabel, type SyncArgs} from './api-changelog-label.ts';

const LABEL = 'changelog: @sentry/api';

function writeSchemas({spec = 'spec', rpc = 'rpc'} = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'api-changelog-label-'));
  const baselineDir = join(dir, 'baseline');
  mkdirSync(baselineDir);
  writeFileSync(join(baselineDir, 'openapi-derefed.json'), 'spec');
  writeFileSync(join(baselineDir, 'rpc_method_schema.json'), 'rpc');
  const prSpecPath = join(dir, 'openapi-derefed.json');
  const prRpcSchemaPath = join(dir, 'rpc_method_schema.json');
  writeFileSync(prSpecPath, spec);
  writeFileSync(prRpcSchemaPath, rpc);
  return {schemasBuilt: true, baselineDir, prSpecPath, prRpcSchemaPath};
}

function run({
  labels = [] as string[],
  removeStatus = undefined as number | undefined,
  schemas = writeSchemas() as Pick<
    SyncArgs,
    'schemasBuilt' | 'baselineDir' | 'prSpecPath' | 'prRpcSchemaPath'
  >,
} = {}) {
  const calls: Array<[string, Record<string, unknown>]> = [];
  const args: SyncArgs = {
    context: {
      payload: {pull_request: {number: 7, labels: labels.map(name => ({name}))}},
      repo: {owner: 'getsentry', repo: 'sentry'},
    },
    core: {info: () => {}},
    github: {
      rest: {
        issues: {
          addLabels: async params => {
            calls.push(['addLabels', params]);
          },
          removeLabel: async params => {
            calls.push(['removeLabel', params]);
            if (removeStatus !== undefined) {
              throw Object.assign(new Error('HTTP error'), {status: removeStatus});
            }
          },
        },
      },
    },
    label: LABEL,
    ...schemas,
  };
  return {calls, result: syncApiChangelogLabel(args)};
}

const target = {owner: 'getsentry', repo: 'sentry', issue_number: 7};

describe('syncApiChangelogLabel', () => {
  it('labels a PR that changes the public spec', async () => {
    const {calls, result} = run({schemas: writeSchemas({spec: 'new spec'})});
    await result;
    assert.deepEqual(calls, [['addLabels', {...target, labels: [LABEL]}]]);
  });

  it('labels a PR that changes the RPC schema', async () => {
    const {calls, result} = run({schemas: writeSchemas({rpc: 'new rpc'})});
    await result;
    assert.deepEqual(calls, [['addLabels', {...target, labels: [LABEL]}]]);
  });

  it('leaves a labelled PR that still changes the spec alone', async () => {
    const {calls, result} = run({
      labels: [LABEL],
      schemas: writeSchemas({spec: 'new spec'}),
    });
    await result;
    assert.deepEqual(calls, []);
  });

  it('leaves an unlabelled PR with unchanged schemas alone', async () => {
    const {calls, result} = run({labels: ['other']});
    await result;
    assert.deepEqual(calls, []);
  });

  it('unlabels a PR whose schemas no longer change', async () => {
    const {calls, result} = run({labels: [LABEL]});
    await result;
    assert.deepEqual(calls, [['removeLabel', {...target, name: LABEL}]]);
  });

  it('unlabels a PR that no longer touches API paths without reading schemas', async () => {
    const {calls, result} = run({
      labels: [LABEL],
      schemas: {
        schemasBuilt: false,
        baselineDir: '/missing',
        prSpecPath: '/missing/openapi-derefed.json',
        prRpcSchemaPath: '/missing/rpc_method_schema.json',
      },
    });
    await result;
    assert.deepEqual(calls, [['removeLabel', {...target, name: LABEL}]]);
  });

  it('ignores a label someone already removed', async () => {
    const {result} = run({labels: [LABEL], removeStatus: 404});
    await result;
  });

  it('rethrows other errors removing the label', async () => {
    const {result} = run({labels: [LABEL], removeStatus: 500});
    await assert.rejects(result, {status: 500});
  });

  it('fails when a built schema is missing', async () => {
    const schemas = writeSchemas();
    const {result} = run({schemas: {...schemas, prRpcSchemaPath: '/missing.json'}});
    await assert.rejects(result, {code: 'ENOENT'});
  });
});
