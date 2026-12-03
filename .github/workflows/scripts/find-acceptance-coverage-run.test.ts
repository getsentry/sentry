import assert from 'node:assert/strict';
import {describe, it} from 'node:test';

import {
  type Artifact,
  findAcceptanceCoverageRun,
  type FindArgs,
  newestMasterRunId,
} from './find-acceptance-coverage-run.ts';

const REPO_ID = 873328;

function artifact(
  runId: number,
  createdAt: string,
  overrides: {expired?: boolean; headBranch?: string; headRepositoryId?: number} = {}
): Artifact {
  return {
    created_at: createdAt,
    expired: overrides.expired ?? false,
    workflow_run: {
      id: runId,
      repository_id: REPO_ID,
      head_repository_id: overrides.headRepositoryId ?? REPO_ID,
      head_branch: overrides.headBranch ?? 'master',
    },
  };
}

describe('newestMasterRunId', () => {
  it('picks the newest run on master', () => {
    const runId = newestMasterRunId([
      artifact(1, '2026-11-30T06:21:00Z'),
      artifact(3, '2026-12-02T06:21:00Z'),
      artifact(2, '2026-12-01T06:21:00Z'),
    ]);
    assert.equal(runId, 3);
  });

  it('skips expired artifacts, other branches, and forks', () => {
    const runId = newestMasterRunId([
      artifact(4, '2026-12-04T00:00:00Z', {expired: true}),
      artifact(3, '2026-12-03T00:00:00Z', {headBranch: 'feature'}),
      artifact(2, '2026-12-02T00:00:00Z', {headRepositoryId: 1}),
      artifact(1, '2026-12-01T00:00:00Z'),
    ]);
    assert.equal(runId, 1);
  });

  it('returns null without a usable artifact', () => {
    assert.equal(newestMasterRunId([]), null);
    assert.equal(
      newestMasterRunId([artifact(1, '2026-12-01T00:00:00Z', {expired: true})]),
      null
    );
  });
});

describe('findAcceptanceCoverageRun', () => {
  function args(artifacts: Artifact[]) {
    const calls: unknown[] = [];
    const outputs: Record<string, string> = {};
    const findArgs: FindArgs = {
      artifactName: 'acceptance-coverage',
      context: {repo: {owner: 'getsentry', repo: 'sentry'}},
      core: {
        info: () => {},
        setOutput: (name, value) => {
          outputs[name] = value;
        },
      },
      github: {
        rest: {
          actions: {
            listArtifactsForRepo: params => {
              calls.push(params);
              return Promise.resolve({data: {artifacts}});
            },
          },
        },
      },
    };
    return {calls, findArgs, outputs};
  }

  it('sets run-id to the newest run on master', async () => {
    const {calls, findArgs, outputs} = args([artifact(7, '2026-12-01T06:21:00Z')]);
    await findAcceptanceCoverageRun(findArgs);
    assert.deepEqual(calls, [
      {owner: 'getsentry', repo: 'sentry', name: 'acceptance-coverage', per_page: 100},
    ]);
    assert.deepEqual(outputs, {'run-id': '7'});
  });

  it('sets no run-id without a usable artifact', async () => {
    const {findArgs, outputs} = args([]);
    await findAcceptanceCoverageRun(findArgs);
    assert.deepEqual(outputs, {});
  });

  it('rejects a missing artifact name instead of listing every artifact', async () => {
    const {calls, findArgs} = args([]);
    findArgs.artifactName = '';
    await assert.rejects(findAcceptanceCoverageRun(findArgs), /artifactName is required/);
    assert.deepEqual(calls, []);
  });

  it('lets API errors throw', async () => {
    const {findArgs} = args([]);
    findArgs.github.rest.actions.listArtifactsForRepo = () =>
      Promise.reject(new Error('HTTP 500'));
    await assert.rejects(findAcceptanceCoverageRun(findArgs), /HTTP 500/);
  });
});
