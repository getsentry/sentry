import assert from 'node:assert/strict';
import {describe, it} from 'node:test';

import {
  postDesignEngineeringReview,
  REVIEW_LABEL,
  type PostArgs,
} from './design-engineering-review-slack.ts';

const WEBHOOK = 'https://hooks.slack.com/triggers/T000/1/abc';

function run({
  action = 'labeled',
  draft = true,
  labels = [] as string[],
  webhookUrl = WEBHOOK as string | undefined,
  status = 200,
} = {}) {
  const posts: Array<{url: string; init: RequestInit}> = [];
  const addedLabels: string[][] = [];
  const args: PostArgs = {
    context: {
      payload: {
        action,
        pull_request: {
          draft,
          html_url: 'https://github.com/getsentry/sentry/pull/7',
          number: 7,
          title: 'feat(ui): Add a thing',
          user: {login: 'author'},
        },
        sender: {login: 'labeler'},
      },
      repo: {owner: 'getsentry', repo: 'sentry'},
    },
    core: {info: () => {}},
    github: {
      rest: {
        issues: {
          addLabels: async params => {
            addedLabels.push(params.labels);
          },
          listLabelsOnIssue: async () => ({data: labels.map(name => ({name}))}),
        },
      },
    },
    webhookUrl,
    fetch: async (url, init) => {
      posts.push({url: String(url), init: init!});
      return new Response(status === 200 ? 'ok' : 'invalid_payload', {status});
    },
  };
  return {posts, addedLabels, result: postDesignEngineeringReview(args)};
}

describe('postDesignEngineeringReview', () => {
  it('posts a labeled PR to the webhook', async () => {
    const {posts, addedLabels, result} = run({labels: [REVIEW_LABEL]});
    await result;
    assert.equal(posts.length, 1);
    assert.equal(posts[0]!.url, WEBHOOK);
    assert.equal(posts[0]!.init.method, 'POST');
    assert.deepEqual(posts[0]!.init.headers, {'Content-Type': 'application/json'});
    assert.deepEqual(JSON.parse(posts[0]!.init.body as string), {
      title: 'feat(ui): Add a thing',
      url: 'https://github.com/getsentry/sentry/pull/7',
      author: 'author',
      draft: 'yes',
      labeled_by: 'labeler',
    });
    assert.deepEqual(addedLabels, []);
  });

  it('says a ready PR is not a draft', async () => {
    const {posts, result} = run({draft: false});
    await result;
    assert.equal(JSON.parse(posts[0]!.init.body as string).draft, 'no');
  });

  for (const action of ['review_requested', 'ready_for_review']) {
    it(`posts and labels an unlabeled PR on ${action}`, async () => {
      const {posts, addedLabels, result} = run({action, draft: false});
      await result;
      assert.equal(posts.length, 1);
      assert.deepEqual(addedLabels, [[REVIEW_LABEL]]);
    });

    it(`skips an already labeled PR on ${action}`, async () => {
      const {posts, addedLabels, result} = run({
        action,
        draft: false,
        labels: [REVIEW_LABEL],
      });
      await result;
      assert.deepEqual(posts, []);
      assert.deepEqual(addedLabels, []);
    });
  }

  it('fails without a webhook and posts nothing', async () => {
    const {posts, result} = run({webhookUrl: ''});
    await assert.rejects(result, /DESIGN_ENG_REVIEW_SLACK_WEBHOOK is not set/);
    assert.deepEqual(posts, []);
  });

  it('leaves the PR unlabeled when Slack rejects the post', async () => {
    const {addedLabels, result} = run({action: 'review_requested', status: 400});
    await assert.rejects(result, /responded 400: invalid_payload/);
    assert.deepEqual(addedLabels, []);
  });
});
