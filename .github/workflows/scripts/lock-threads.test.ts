import assert from 'node:assert/strict';
import {describe, it} from 'node:test';

import {lockThreads} from './lock-threads.ts';

const NOW = new Date('2026-01-31T12:00:00Z');

function setup(results: Record<string, number[]>, lockError?: Error) {
  const queries: string[] = [];
  const locked: number[] = [];
  const args = {
    context: {repo: {owner: 'getsentry', repo: 'example'}},
    core: {info: () => {}},
    github: {
      rest: {
        issues: {
          lock: ({issue_number}: {issue_number: number}) => {
            if (lockError) {
              return Promise.reject(lockError);
            }
            locked.push(issue_number);
            return Promise.resolve();
          },
        },
        search: {
          issuesAndPullRequests: ({q}: {q: string}) => {
            queries.push(q);
            const type = q.includes('is:issue') ? 'issue' : 'pull-request';
            const items = (results[type] ?? []).map(number => ({number}));
            return Promise.resolve({data: {items, total_count: items.length}});
          },
        },
      },
    },
    pauseMs: 0,
  };
  return {args, locked, queries};
}

describe('lockThreads', () => {
  it('searches for closed, unlocked threads idle for 15 days', async t => {
    t.mock.timers.enable({apis: ['Date'], now: NOW});
    const {args, queries} = setup({});

    await lockThreads(args);

    const filters = 'is:closed is:unlocked updated:<2026-01-16T12:00:00.000Z';
    assert.deepEqual(queries, [
      `repo:getsentry/example is:issue ${filters}`,
      `repo:getsentry/example is:pull-request ${filters}`,
    ]);
  });

  it('locks every issue and pull request it finds', async () => {
    const {args, locked} = setup({issue: [1, 2], 'pull-request': [3]});

    await lockThreads(args);

    assert.deepEqual(locked, [1, 2, 3]);
  });

  it('locks nothing when there are no matches', async () => {
    const {args, locked} = setup({});

    await lockThreads(args);

    assert.deepEqual(locked, []);
  });

  it('fails the run when a lock request fails', async () => {
    const {args} = setup({issue: [1]}, new Error('forbidden'));

    await assert.rejects(lockThreads(args), /forbidden/);
  });
});
