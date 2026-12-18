import assert from 'node:assert/strict';
import {describe, it} from 'node:test';

import {
  JUNIOR_LOGIN,
  postDesignEngineeringReview,
  REVIEW_LABEL,
  type PostArgs,
} from './design-engineering-review-slack.ts';

const WEBHOOK = 'https://hooks.slack.com/triggers/T000/1/abc';

type Payload = PostArgs['context']['payload'];

function labeled(overrides: Partial<Payload['pull_request']> = {}): Payload {
  return {
    action: 'labeled',
    label: {name: REVIEW_LABEL},
    pull_request: {
      assignees: [],
      draft: true,
      html_url: 'https://github.com/getsentry/sentry/pull/7',
      labels: [{name: REVIEW_LABEL}],
      title: 'feat(ui): Add a thing',
      user: {login: 'author'},
      ...overrides,
    },
    sender: {login: 'labeler'},
  };
}

function juniorPr(
  action: string,
  overrides: Partial<Payload['pull_request']> = {},
  extra: Partial<Payload> = {}
): Payload {
  return {
    action,
    pull_request: {
      assignees: [{login: 'priscilawebdev'}],
      draft: false,
      html_url: 'https://github.com/getsentry/sentry/pull/8',
      labels: [],
      title: 'fix(ui): Fix a thing',
      user: {login: JUNIOR_LOGIN},
      ...overrides,
    },
    sender: {login: JUNIOR_LOGIN},
    ...extra,
  };
}

function run({
  payload = labeled(),
  webhookUrl = WEBHOOK as string | undefined,
  status = 200,
}: {payload?: Payload; status?: number; webhookUrl?: string | undefined} = {}) {
  const calls: Array<{init: RequestInit; url: string}> = [];
  const args: PostArgs = {
    context: {payload},
    core: {info: () => {}},
    webhookUrl,
    fetch: async (url, init) => {
      calls.push({url: String(url), init: init!});
      return new Response(status === 200 ? 'ok' : 'invalid_payload', {status});
    },
  };
  return {calls, result: postDesignEngineeringReview(args)};
}

const posted = (calls: Array<{init: RequestInit}>) =>
  calls.map(call => JSON.parse(call.init.body as string));

describe('postDesignEngineeringReview', () => {
  it('posts a labeled PR to the webhook', async () => {
    const {calls, result} = run();
    await result;
    assert.equal(calls.length, 1);
    assert.equal(calls[0]!.url, WEBHOOK);
    assert.equal(calls[0]!.init.method, 'POST');
    assert.deepEqual(calls[0]!.init.headers, {'Content-Type': 'application/json'});
    assert.deepEqual(posted(calls), [
      {
        title: 'feat(ui): Add a thing',
        url: 'https://github.com/getsentry/sentry/pull/7',
        author: 'author',
        draft: 'yes',
        labeled_by: 'labeler',
      },
    ]);
  });

  it('says a ready PR is not a draft', async () => {
    const {calls, result} = run({payload: labeled({draft: false})});
    await result;
    assert.equal(posted(calls)[0].draft, 'no');
  });

  it('ignores other labels', async () => {
    const {calls, result} = run({
      payload: {...labeled(), label: {name: 'Scope: Frontend'}},
    });
    await result;
    assert.deepEqual(calls, []);
  });

  it('posts a ready Junior PR as its design engineer assignee', async () => {
    const {calls, result} = run({payload: juniorPr('ready_for_review')});
    await result;
    assert.deepEqual(posted(calls), [
      {
        title: 'fix(ui): Fix a thing',
        url: 'https://github.com/getsentry/sentry/pull/8',
        author: 'priscilawebdev',
        draft: 'no',
        labeled_by: JUNIOR_LOGIN,
      },
    ]);
  });

  it('posts a Junior PR when a design engineer is assigned', async () => {
    const {calls, result} = run({
      payload: juniorPr(
        'assigned',
        {assignees: [{login: 'someone'}, {login: 'TkDodo'}]},
        {assignee: {login: 'TkDodo'}}
      ),
    });
    await result;
    assert.equal(posted(calls)[0].author, 'TkDodo');
  });

  it('skips assigning someone else to a Junior PR', async () => {
    const {calls, result} = run({
      payload: juniorPr(
        'assigned',
        {assignees: [{login: 'TkDodo'}, {login: 'someone'}]},
        {assignee: {login: 'someone'}}
      ),
    });
    await result;
    assert.deepEqual(calls, []);
  });

  it('skips Junior PRs without a design engineer assignee', async () => {
    const {calls, result} = run({
      payload: juniorPr('ready_for_review', {assignees: [{login: 'someone'}]}),
    });
    await result;
    assert.deepEqual(calls, []);
  });

  it('skips draft Junior PRs', async () => {
    const {calls, result} = run({
      payload: juniorPr('assigned', {draft: true}, {assignee: {login: 'TkDodo'}}),
    });
    await result;
    assert.deepEqual(calls, []);
  });

  it('skips Junior PRs that the label already posted', async () => {
    const {calls, result} = run({
      payload: juniorPr('ready_for_review', {labels: [{name: REVIEW_LABEL}]}),
    });
    await result;
    assert.deepEqual(calls, []);
  });

  it('skips PRs that Junior did not open', async () => {
    const {calls, result} = run({
      payload: juniorPr('ready_for_review', {user: {login: 'priscilawebdev'}}),
    });
    await result;
    assert.deepEqual(calls, []);
  });

  it('fails without a webhook and posts nothing', async () => {
    const {calls, result} = run({webhookUrl: ''});
    await assert.rejects(result, /DESIGN_ENG_REVIEW_SLACK_WEBHOOK is not set/);
    assert.deepEqual(calls, []);
  });

  it('fails when Slack rejects the post', async () => {
    const {result} = run({status: 400});
    await assert.rejects(result, /responded 400: invalid_payload/);
  });
});
