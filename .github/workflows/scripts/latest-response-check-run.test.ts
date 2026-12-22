import assert from 'node:assert/strict';
import {describe, it} from 'node:test';

import {
  REPORT_ARTIFACT_PREFIX,
  setLatestResponseCheckRun,
} from './latest-response-check-run.ts';

interface FakeRun {
  // the artifact names it uploaded
  artifacts: string[];
  id: number;
  // how many backend test shards it ran
  shards: number;
}

/**
 * Runs setLatestResponseCheckRun against fake runs, newest first
 * `runs` master's successful backend runs
 * `requireComplete` whether every shard has to have uploaded its report
 * Returns the outputs it set and the notices it wrote
 */
async function find(runs: FakeRun[], requireComplete: boolean) {
  const outputs: Record<string, string> = {};
  const notices: string[] = [];
  const byId = new Map<number, FakeRun>();
  for (const run of runs) {
    byId.set(run.id, run);
  }
  const workflowRuns: Array<{head_sha: string; id: number}> = [];
  for (const run of runs) {
    workflowRuns.push({id: run.id, head_sha: `sha${run.id}`});
  }

  // paginate gets the endpoint and returns every page's items at once
  const github = {
    paginate: async (route: unknown, params: Record<string, unknown>) => {
      const run = byId.get(params.run_id as number)!;
      const items: Array<{name: string}> = [];
      if (route === 'listWorkflowRunArtifacts') {
        for (const name of run.artifacts) {
          items.push({name});
        }
        return items;
      }
      items.push({name: 'files-changed'});
      for (let shard = 0; shard < run.shards; shard++) {
        items.push({name: `backend test (${shard})`});
      }
      return items;
    },
    rest: {
      actions: {
        listWorkflowRuns: async () => ({data: {workflow_runs: workflowRuns}}),
        listWorkflowRunArtifacts: 'listWorkflowRunArtifacts',
        listJobsForWorkflowRun: 'listJobsForWorkflowRun',
      },
    },
  };
  const core = {
    info: () => {},
    notice: (message: string) => {
      notices.push(message);
    },
    setOutput: (name: string, value: string) => {
      outputs[name] = value;
    },
  };

  await setLatestResponseCheckRun({
    github,
    context: {repo: {owner: 'getsentry', repo: 'sentry'}},
    core,
    requireComplete,
  });
  return {outputs, notices};
}

/**
 * The report artifact names of a run's shards
 * `id` the run
 * `shards` how many shards uploaded one
 */
function reports(id: number, shards: number): string[] {
  const names: string[] = [];
  for (let shard = 0; shard < shards; shard++) {
    names.push(`${REPORT_ARTIFACT_PREFIX}${id}-${shard}`);
  }
  return names;
}

describe('setLatestResponseCheckRun', () => {
  it('skips runs with no reports it can read', async () => {
    const {outputs} = await find(
      [
        // a commit that only changed the frontend ran no backend tests
        {id: 4, artifacts: ['backend-resource-usage-4'], shards: 0},
        // a run from before the reports' version changed
        {
          id: 3,
          artifacts: ['openapi-response-check-3-0', 'openapi-response-check-3-1'],
          shards: 2,
        },
        {id: 2, artifacts: reports(2, 2), shards: 2},
      ],
      true
    );

    assert.deepEqual(outputs, {'run-id': '2'});
  });

  it("skips a run missing a shard's reports when every shard is required", async () => {
    const {outputs} = await find(
      [
        {id: 3, artifacts: reports(3, 1), shards: 2},
        {id: 2, artifacts: reports(2, 2), shards: 2},
      ],
      true
    );

    assert.deepEqual(outputs, {'run-id': '2'});
  });

  it("uses a run missing a shard's reports when not every shard is required", async () => {
    const {outputs} = await find(
      [
        {id: 3, artifacts: reports(3, 1), shards: 2},
        {id: 2, artifacts: reports(2, 2), shards: 2},
      ],
      false
    );

    assert.deepEqual(outputs, {'run-id': '3'});
  });

  it('sets an empty run id and a notice when no run has reports to use', async () => {
    const {outputs, notices} = await find(
      [{id: 3, artifacts: ['backend-resource-usage-3'], shards: 0}],
      true
    );

    assert.deepEqual(outputs, {'run-id': ''});
    assert.equal(notices.length, 1);
  });
});
