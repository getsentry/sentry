import assert from 'node:assert/strict';
import {describe, it} from 'node:test';

import {
  postDesignEngineeringReview,
  type PostArgs,
} from './design-engineering-review-slack.ts';

const WEBHOOK = 'https://hooks.slack.com/triggers/T000/1/abc';

function run({
  draft = true,
  webhookUrl = WEBHOOK as string | undefined,
  status = 200,
} = {}) {
  const calls: Array<{url: string; init: RequestInit}> = [];
  const args: PostArgs = {
    context: {
      payload: {
        pull_request: {
          draft,
          html_url: 'https://github.com/getsentry/sentry/pull/7',
          title: 'feat(ui): Add a thing',
          user: {login: 'author'},
        },
        sender: {login: 'labeler'},
      },
    },
    core: {info: () => {}},
    webhookUrl,
    fetch: async (url, init) => {
      calls.push({url: String(url), init: init!});
      return new Response(status === 200 ? 'ok' : 'invalid_payload', {status});
    },
  };
  return {calls, result: postDesignEngineeringReview(args)};
}

describe('postDesignEngineeringReview', () => {
  it('posts the PR to the webhook', async () => {
    const {calls, result} = run();
    await result;
    assert.equal(calls.length, 1);
    assert.equal(calls[0]!.url, WEBHOOK);
    assert.equal(calls[0]!.init.method, 'POST');
    assert.deepEqual(calls[0]!.init.headers, {'Content-Type': 'application/json'});
    assert.deepEqual(JSON.parse(calls[0]!.init.body as string), {
      title: 'feat(ui): Add a thing',
      url: 'https://github.com/getsentry/sentry/pull/7',
      author: 'author',
      draft: 'yes',
      labeled_by: 'labeler',
    });
  });

  it('says a ready PR is not a draft', async () => {
    const {calls, result} = run({draft: false});
    await result;
    assert.equal(JSON.parse(calls[0]!.init.body as string).draft, 'no');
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
