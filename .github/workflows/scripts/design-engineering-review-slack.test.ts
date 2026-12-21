import assert from 'node:assert/strict';
import {describe, it} from 'node:test';

import {
  METADATA_EVENT_TYPE,
  postDesignEngineeringReview,
  REVIEW_LABEL,
  updateDesignEngineeringReviewStatus,
  type PostArgs,
  type StatusArgs,
} from './design-engineering-review-slack.ts';

const TOKEN = 'xoxb-test';
const CHANNEL = 'C0123456789';
const PR_URL = 'https://github.com/getsentry/sentry/pull/7';
const CREATED_AT = '2026-01-02T03:04:05Z';

interface SlackCall {
  method: string;
  httpMethod: string;
  authorization: string | undefined;
  body: Record<string, unknown> | undefined;
  query: URLSearchParams;
}

type SlackHandler = (call: SlackCall) => Record<string, unknown>;

/** Records Slack Web API calls and answers them with `handler`. */
function fakeSlack(handler: SlackHandler = () => ({ok: true})) {
  const calls: SlackCall[] = [];
  const fetch: typeof globalThis.fetch = async (input, init) => {
    const url = new URL(String(input));
    const headers = init?.headers as Record<string, string>;
    const call: SlackCall = {
      method: url.pathname.replace('/api/', ''),
      httpMethod: init?.method ?? 'GET',
      authorization: headers.Authorization,
      body: init?.body ? JSON.parse(init.body as string) : undefined,
      query: url.searchParams,
    };
    calls.push(call);
    return Response.json(handler(call));
  };
  return {calls, fetch};
}

function pullRequest(
  overrides: Partial<PostArgs['context']['payload']['pull_request']> = {}
) {
  return {
    created_at: CREATED_AT,
    draft: true,
    html_url: PR_URL,
    merged: false,
    number: 7,
    title: 'feat(ui): Add <Thing> & more',
    user: {login: 'author'},
    ...overrides,
  };
}

function post({
  action = 'labeled',
  draft = true,
  labels = [] as string[],
  token = TOKEN as string | undefined,
  handler = undefined as SlackHandler | undefined,
} = {}) {
  const slack = fakeSlack(handler);
  const addedLabels: string[][] = [];
  const args: PostArgs = {
    context: {
      payload: {action, pull_request: pullRequest({draft}), sender: {login: 'labeler'}},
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
    token,
    channel: CHANNEL,
    fetch: slack.fetch,
  };
  return {calls: slack.calls, addedLabels, result: postDesignEngineeringReview(args)};
}

describe('postDesignEngineeringReview', () => {
  it('posts a labeled PR with the bot token and PR metadata', async () => {
    const {calls, addedLabels, result} = post({labels: [REVIEW_LABEL]});
    await result;
    assert.equal(calls.length, 1);
    assert.equal(calls[0]!.method, 'chat.postMessage');
    assert.equal(calls[0]!.httpMethod, 'POST');
    assert.equal(calls[0]!.authorization, `Bearer ${TOKEN}`);
    assert.deepEqual(calls[0]!.body, {
      channel: CHANNEL,
      text: `_labeler requested your team's review on [sentry#7] <${PR_URL}|feat(ui): Add &lt;Thing&gt; &amp; more> (draft)_`,
      metadata: {event_type: METADATA_EVENT_TYPE, event_payload: {pr: 7}},
      unfurl_links: false,
    });
    assert.deepEqual(addedLabels, []);
  });

  it('says a ready PR is not a draft', async () => {
    const {calls, result} = post({draft: false});
    await result;
    assert.match(
      calls[0]!.body!.text as string,
      /\|feat\(ui\): Add &lt;Thing&gt; &amp; more>_$/
    );
  });

  for (const action of ['review_requested', 'ready_for_review']) {
    it(`posts and labels an unlabeled PR on ${action}`, async () => {
      const {calls, addedLabels, result} = post({action, draft: false});
      await result;
      assert.deepEqual(
        calls.map(({method}) => method),
        ['chat.postMessage']
      );
      assert.deepEqual(addedLabels, [[REVIEW_LABEL]]);
    });

    it(`skips an already labeled PR on ${action}`, async () => {
      const {calls, addedLabels, result} = post({
        action,
        draft: false,
        labels: [REVIEW_LABEL],
      });
      await result;
      assert.deepEqual(calls, []);
      assert.deepEqual(addedLabels, []);
    });
  }

  it('fails without a token and posts nothing', async () => {
    const {calls, result} = post({token: ''});
    await assert.rejects(result, /DESIGN_ENG_REVIEW_SLACK_BOT_TOKEN is not set/);
    assert.deepEqual(calls, []);
  });

  it('fails on ok:false and leaves the PR unlabeled', async () => {
    const {addedLabels, result} = post({
      action: 'review_requested',
      handler: () => ({ok: false, error: 'not_in_channel'}),
    });
    await assert.rejects(result, /chat\.postMessage failed: not_in_channel/);
    assert.deepEqual(addedLabels, []);
  });
});

const POSTED_SENTENCE = `labeler requested your team's review on [sentry#7] <${PR_URL}|feat(ui): Add a thing>`;
const POSTED_TEXT = `_${POSTED_SENTENCE}_`;
const DRAFT_TEXT = `_${POSTED_SENTENCE} (draft)_`;

function postedMessage(pr: number, text = POSTED_TEXT) {
  return {
    ts: `1700000000.00000${pr}`,
    text,
    metadata: {event_type: METADATA_EVENT_TYPE, event_payload: {pr}},
  };
}

function updateStatus({
  eventName = 'pull_request_target',
  action = 'closed',
  merged = false,
  draft = false,
  review = undefined as StatusArgs['context']['payload']['review'],
  token = TOKEN as string | undefined,
  pages = [[postedMessage(7)]] as Array<Array<ReturnType<typeof postedMessage>>>,
  reaction = {ok: true} as Record<string, unknown>,
} = {}) {
  const info: string[] = [];
  const slack = fakeSlack(call => {
    if (call.method === 'conversations.history') {
      const page = Number(call.query.get('cursor') ?? 0);
      return {
        ok: true,
        messages: pages[page],
        response_metadata: {next_cursor: page + 1 < pages.length ? String(page + 1) : ''},
      };
    }
    if (call.method === 'reactions.add') {
      return reaction;
    }
    return {ok: true};
  });
  const args: StatusArgs = {
    context: {
      eventName,
      payload: {action, pull_request: pullRequest({merged, draft}), review},
    },
    core: {info: message => info.push(message)},
    token,
    channel: CHANNEL,
    fetch: slack.fetch,
  };
  return {calls: slack.calls, info, result: updateDesignEngineeringReviewStatus(args)};
}

function writes(calls: SlackCall[]) {
  return calls
    .filter(({method}) => method !== 'conversations.history')
    .map(({method, body}) => ({method, body}));
}

describe('updateDesignEngineeringReviewStatus', () => {
  it('searches history since the PR was created, with metadata', async () => {
    const {calls, result} = updateStatus();
    await result;
    const history = calls[0]!;
    assert.equal(history.method, 'conversations.history');
    assert.equal(history.httpMethod, 'GET');
    assert.equal(history.authorization, `Bearer ${TOKEN}`);
    assert.equal(history.query.get('channel'), CHANNEL);
    assert.equal(history.query.get('include_all_metadata'), 'true');
    assert.equal(history.query.get('oldest'), String(Date.parse(CREATED_AT) / 1000));
  });

  const cases = [
    {
      name: 'approved',
      args: {
        eventName: 'pull_request_review',
        action: 'submitted',
        review: {state: 'approved', user: {login: 'reviewer'}},
      },
      line: 'Approved by @reviewer',
      emoji: 'white_check_mark',
      sentence: POSTED_TEXT,
    },
    {
      name: 'merged',
      args: {merged: true},
      line: 'Merged',
      emoji: 'large_purple_circle',
      sentence: `~${POSTED_TEXT}~`,
    },
    {
      name: 'closed',
      args: {merged: false},
      line: 'Closed',
      emoji: 'x',
      sentence: `~${POSTED_TEXT}~`,
    },
  ];

  for (const {name, args, line, emoji, sentence} of cases) {
    it(`appends "${line}", ${sentence === POSTED_TEXT ? 'keeps' : 'strikes'} the message, and reacts when ${name}`, async () => {
      const {calls, result} = updateStatus(args);
      await result;
      const ts = postedMessage(7).ts;
      assert.deepEqual(writes(calls), [
        {
          method: 'chat.update',
          body: {
            channel: CHANNEL,
            ts,
            text: `${sentence} · ${line}`,
            metadata: {event_type: METADATA_EVENT_TYPE, event_payload: {pr: 7}},
          },
        },
        {method: 'reactions.add', body: {channel: CHANNEL, timestamp: ts, name: emoji}},
      ]);
    });
  }

  it('pages through history to find the PR message', async () => {
    const {calls, result} = updateStatus({
      merged: true,
      pages: [[postedMessage(8)], [postedMessage(6), postedMessage(7)]],
    });
    await result;
    const history = calls.filter(({method}) => method === 'conversations.history');
    assert.equal(history.length, 2);
    assert.equal(history[1]!.query.get('cursor'), '1');
    assert.equal(writes(calls)[0]!.body!.ts, postedMessage(7).ts);
  });

  it('changes the draft tag to ready, without a status or reaction', async () => {
    const {calls, result} = updateStatus({
      action: 'ready_for_review',
      pages: [[postedMessage(7, DRAFT_TEXT)]],
    });
    await result;
    assert.deepEqual(writes(calls), [
      {
        method: 'chat.update',
        body: {
          channel: CHANNEL,
          ts: postedMessage(7).ts,
          text: `_${POSTED_SENTENCE} (ready)_`,
          metadata: {event_type: METADATA_EVENT_TYPE, event_payload: {pr: 7}},
        },
      },
    ]);
  });

  it('keeps the draft tag when a draft is approved', async () => {
    const {calls, result} = updateStatus({
      eventName: 'pull_request_review',
      action: 'submitted',
      draft: true,
      review: {state: 'approved', user: {login: 'reviewer'}},
      pages: [[postedMessage(7, DRAFT_TEXT)]],
    });
    await result;
    assert.equal(writes(calls)[0]!.body!.text, `${DRAFT_TEXT} · Approved by @reviewer`);
  });

  it('strikes the message of an approved PR once it closes', async () => {
    const {calls, result} = updateStatus({
      pages: [[postedMessage(7, `${DRAFT_TEXT} · Approved by @reviewer`)]],
    });
    await result;
    assert.equal(
      writes(calls)[0]!.body!.text,
      `~_${POSTED_SENTENCE} (ready)_~ · Approved by @reviewer · Closed`
    );
  });

  it('updates a message posted in the earlier format', async () => {
    const {calls, result} = updateStatus({
      pages: [
        [
          postedMessage(
            7,
            `<${PR_URL}|feat(ui): Add a thing> by @author (draft), requested by @labeler`
          ),
        ],
      ],
    });
    await result;
    assert.equal(
      writes(calls)[0]!.body!.text,
      `~<${PR_URL}|feat(ui): Add a thing> by @author (ready), requested by @labeler~ · Closed`
    );
  });

  it('does not change a message that already shows the status', async () => {
    const {calls, result} = updateStatus({
      pages: [[postedMessage(7, `~${POSTED_TEXT}~ · Closed`)]],
    });
    await result;
    assert.deepEqual(
      writes(calls).map(({method}) => method),
      ['reactions.add']
    );
  });

  it('succeeds without changes when no message has the PR metadata', async () => {
    const {calls, info, result} = updateStatus({
      pages: [[postedMessage(8), {ts: '1.1', text: 'webhook post'} as never]],
    });
    await result;
    assert.deepEqual(writes(calls), []);
    assert.match(info.join('\n'), /No design engineering Slack message found/);
  });

  it('ignores already_reacted', async () => {
    const {result} = updateStatus({reaction: {ok: false, error: 'already_reacted'}});
    await result;
  });

  it('fails on other reaction errors', async () => {
    const {result} = updateStatus({reaction: {ok: false, error: 'invalid_name'}});
    await assert.rejects(result, /reactions\.add failed: invalid_name/);
  });

  it('fails without a token and calls nothing', async () => {
    const {calls, result} = updateStatus({token: ''});
    await assert.rejects(result, /DESIGN_ENG_REVIEW_SLACK_BOT_TOKEN is not set/);
    assert.deepEqual(calls, []);
  });
});
