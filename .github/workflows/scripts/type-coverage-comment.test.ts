import assert from 'node:assert/strict';
import {describe, it} from 'node:test';

import {syncTypeCoverageComment} from './type-coverage-comment.ts';

interface CommentCall {
  body: string;
  comment_id?: number;
  issue_number?: number;
}

const REPORT = '<!-- TYPE_COVERAGE_DIFF -->\n## 📊 Type Coverage Diff\n\nnew issues';

const ours = {
  id: 99,
  body: '<!-- TYPE_COVERAGE_DIFF -->\nold',
  user: {login: 'github-actions[bot]'},
};

// fakes the github-script client and records the comment calls the script makes
async function run(body: string, comments: unknown[] = []) {
  const calls = {create: [] as CommentCall[], update: [] as CommentCall[]};
  const github = {
    rest: {
      issues: {
        listComments: 'listComments',
        createComment: async (params: CommentCall) => {
          calls.create.push(params);
        },
        updateComment: async (params: CommentCall) => {
          calls.update.push(params);
        },
      },
    },
    paginate: async () => comments,
  };
  const context = {
    repo: {owner: 'getsentry', repo: 'sentry'},
    payload: {pull_request: {number: 42}},
  };
  await syncTypeCoverageComment({github, context, core: {info: () => {}}, body} as any);
  return calls;
}

describe('syncTypeCoverageComment', () => {
  it('posts the report when the PR has no comment yet', async () => {
    const calls = await run(REPORT);
    assert.deepEqual(calls.create, [
      {owner: 'getsentry', repo: 'sentry', issue_number: 42, body: REPORT},
    ]);
    assert.deepEqual(calls.update, []);
  });

  it('replaces its own comment with the new report', async () => {
    const calls = await run(REPORT, [ours]);
    assert.deepEqual(calls.create, []);
    assert.deepEqual(calls.update, [
      {owner: 'getsentry', repo: 'sentry', comment_id: 99, body: REPORT},
    ]);
  });

  it('marks its own comment clean when the report is empty', async () => {
    const calls = await run('', [ours]);
    assert.equal(calls.create.length, 0);
    assert.equal(calls.update.length, 1);
    assert.equal(calls.update[0]!.comment_id, 99);
    assert.match(
      calls.update[0]!.body,
      /^<!-- TYPE_COVERAGE_DIFF -->\n.*✅ no issues found$/s
    );
  });

  it('does nothing when the report is empty and there is no comment', async () => {
    const calls = await run('');
    assert.deepEqual(calls, {create: [], update: []});
  });

  it('ignores a marked comment someone else wrote', async () => {
    const quoted = {...ours, id: 7, user: {login: 'someone'}};
    const calls = await run(REPORT, [quoted]);
    assert.equal(calls.update.length, 0);
    assert.equal(calls.create.length, 1);
  });
});
