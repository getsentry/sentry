import assert from 'node:assert/strict';
import {mkdtempSync, readFileSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {describe, it} from 'node:test';

import {
  currentReviews,
  findPostRun,
  postDesignEngineeringReview,
  renderMessage as renderReview,
  requesterOf,
  REVIEW_LABEL,
  reviewStatus,
  updateDesignEngineeringReviewStatus,
  type Args,
  type PullRequest,
  type Review,
} from './design-engineering-review-slack.ts';

const TOKEN = 'xoxb-test';
const CHANNEL = 'C0123456789';
const PR_URL = 'https://github.com/getsentry/sentry/pull/7';
const CREATED_AT = '2026-01-02T03:04:05Z';
const TS = '1700000000.000007';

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

function user(login: string) {
  return {login, avatar_url: `https://avatars.example.com/${login}`};
}

const REPO = {default_branch: 'master', full_name: 'getsentry/sentry'};

function branch(ref: string, repo: PullRequest['base']['repo'] = REPO) {
  return {ref, repo, sha: `${ref}-sha`};
}

function pullRequest(overrides: Partial<PullRequest> = {}): PullRequest {
  return {
    assignees: [],
    base: branch('master'),
    body: null,
    created_at: CREATED_AT,
    draft: false,
    head: branch('author/thing'),
    html_url: PR_URL,
    merged: false,
    number: 7,
    requested_reviewers: [],
    requested_teams: [],
    state: 'open',
    title: 'feat(ui): Add <Thing> & more',
    user: user('author'),
    ...overrides,
  };
}

function review(login: string, state: Review['state']): Review {
  return {state, user: user(login)};
}

function renderMessage(
  pr: PullRequest,
  reviews: Review[] = [],
  options?: Parameters<typeof renderReview>[3]
) {
  return renderReview(pr, 'sentry', reviewStatus(pr, reviews), options);
}

function args({
  action = 'labeled',
  pr = pullRequest(),
  labels = [] as string[],
  reviews = [] as Review[],
  // other open PRs, as base <- head
  pulls = [] as Array<[base: string, head: string]>,
  // the PR's issue events, oldest first
  events = [] as Array<{
    event: string;
    created_at: string;
    requested_team?: {slug: string};
  }>,
  // the Slack message's timestamp, as a post recorded it
  ts = undefined as string | undefined,
  // artifacts named for the PR, newest first, by the run that uploaded them
  artifacts = [] as Array<{event: string; path: string; expired?: boolean}>,
  token = TOKEN as string | undefined,
  handler = (() => ({ok: true, ts: TS})) as SlackHandler,
} = {}) {
  const slack = fakeSlack(handler);
  const addedLabels: string[][] = [];
  const info: string[] = [];
  const messageDir = mkdtempSync(join(tmpdir(), 'design-engineering-review-slack-'));
  if (ts !== undefined) {
    writeFileSync(join(messageDir, 'ts'), ts);
  }
  const value: Args = {
    context: {
      payload: {action, pull_request: pr},
      repo: {owner: 'getsentry', repo: 'sentry'},
    },
    core: {info: message => info.push(message)},
    github: {
      rest: {
        actions: {
          getWorkflowRun: async ({run_id}) => ({data: artifacts[run_id - 1]!}),
          listArtifactsForRepo: async ({name}) => ({
            data: {
              artifacts:
                name === 'design-engineering-review-slack-7'
                  ? artifacts.map(({expired = false}, i) => ({
                      expired,
                      workflow_run: {id: i + 1},
                    }))
                  : [],
            },
          }),
        },
        issues: {
          addLabels: async params => {
            addedLabels.push(params.labels);
          },
          listEvents: async () => ({data: events}),
          listLabelsOnIssue: async () => ({data: labels.map(name => ({name}))}),
        },
        pulls: {
          get: async () => ({data: pr}),
          list: async ({base, head}) => ({
            data: pulls
              .filter(
                ([pullBase, pullHead]) =>
                  (base === undefined || pullBase === base) &&
                  (head === undefined || `getsentry:${pullHead}` === head)
              )
              .map(([pullBase, pullHead]) => ({
                base: {ref: pullBase},
                head: {ref: pullHead},
              })),
          }),
          listReviews: async () => ({data: reviews}),
        },
      },
    },
    token,
    channel: CHANNEL,
    fetch: slack.fetch,
    messageDir,
  };
  // the timestamp the post recorded, if it did
  const recorded = () => {
    try {
      return readFileSync(join(messageDir, 'ts'), 'utf8');
    } catch {
      return null;
    }
  };
  return {args: value, calls: slack.calls, addedLabels, info, recorded};
}

interface Element {
  alt_text?: string;
  name?: string;
  type?: string;
  elements?: Element[];
  style?: {bold?: boolean; strike?: boolean};
  text?: string;
}

interface Layout {
  fallback: Array<{text?: {text: string}}>;
  grid_lines: string;
  label: string;
  rows: Array<{items: Array<{block: {elements: Element[]}}>}>;
}

/**
 * The card's parts in reading order, with avatars as their logins: the title
 * (bold, or struck through), who opened it, and the status's emoji followed
 * by the reviewers.
 */
function card(message: {blocks: unknown[]}) {
  const [layout] = message.blocks as [Layout];
  const [titleRow, mainRow] = layout.rows;
  const [icon, , link] = titleRow!.items[0]!.block.elements[0]!.elements!;
  const names = (elements: Element[]) =>
    elements.map(element => element.alt_text ?? element.text);
  return {
    layout,
    title: link!.style?.strike ? `~${link!.text}~` : `*${link!.text}*`,
    author: names(mainRow!.items[0]!.block.elements),
    // the emoji before the title, then the reviewers
    status: names([
      {text: `:${icon!.name}:`},
      ...(mainRow!.items[1]?.block.elements ?? []),
    ]),
  };
}

const TITLE = 'feat(ui): Add <Thing> & more';
const LINK = `<${PR_URL}|feat(ui): Add &lt;Thing&gt; &amp; more>`;

describe('renderMessage', () => {
  it('renders a bordered card with a fallback for a PR awaiting review', () => {
    const message = renderMessage(
      pullRequest({requested_teams: [{slug: 'design-engineering'}]}),
      []
    );
    assert.equal(
      message.text,
      'Awaiting review: feat(ui): Add &lt;Thing&gt; &amp; more (sentry#7)'
    );
    const {layout, title, author, status} = card(message);
    assert.equal(layout.grid_lines, 'outer');
    assert.equal(layout.label, `Awaiting review: ${TITLE}`);
    assert.equal(title, `*${TITLE}*`);
    assert.deepEqual(author, ['author', `author · sentry#7`]);
    assert.deepEqual(status, [':hourglass:']);
    assert.equal(layout.rows.length, 2);
    assert.equal(layout.fallback[0]!.text!.text, `:hourglass: *${LINK}*`);
  });

  const statuses: Array<[string, Partial<PullRequest>, Review[], string, string]> = [
    ['draft', {draft: true}, [], `*${TITLE}*`, ':github-draft:'],
    [
      'an approved draft',
      {draft: true},
      [review('a', 'APPROVED')],
      `~${TITLE}~`,
      ':github-draft:',
    ],
    // a comment alone, from anyone, doesn't settle it
    ['reviewed', {}, [review('a', 'COMMENTED')], `*${TITLE}*`, ':github-replied:'],
    ['approved', {}, [review('a', 'APPROVED')], `~${TITLE}~`, ':github-approved:'],
    [
      'changes requested over an approval',
      {},
      [review('a', 'APPROVED'), review('b', 'CHANGES_REQUESTED')],
      `~${TITLE}~`,
      ':github-blocked:',
    ],
    ['merged', {state: 'closed', merged: true}, [], `~${TITLE}~`, ':github-merged:'],
    ['closed', {state: 'closed'}, [], `~${TITLE}~`, ':github-closed:'],
  ];

  for (const [name, pr, reviews, title, status] of statuses) {
    it(`shows ${name}, struck through once approved, blocked or finished`, () => {
      const rendered = card(renderMessage(pullRequest(pr), reviews));
      assert.equal(rendered.title, title);
      assert.equal(rendered.status[0], status);
    });
  }

  it('shows every group of reviewers behind its status emoji, and drops who is still requested', () => {
    const {status} = card(
      renderMessage(pullRequest({requested_reviewers: [user('waiting')]}), [
        review('approver', 'APPROVED'),
        review('blocker', 'CHANGES_REQUESTED'),
        review('commenter', 'COMMENTED'),
      ])
    );
    assert.deepEqual(status, [
      ':github-blocked:',
      ':github-approved:',
      'approver',
      ' ',
      ':github-blocked:',
      'blocker',
      ' ',
      ':github-replied:',
      'commenter',
    ]);
  });

  it('stays bold while design engineering is still requested, whoever approved it', () => {
    const pr = pullRequest({requested_teams: [{slug: 'design-engineering'}]});
    const {title, status} = card(renderMessage(pr, [review('a', 'APPROVED')]));
    assert.equal(title, `*${TITLE}*`);
    assert.equal(status[0], ':github-approved:');
  });

  it('only shows people asked by name, not teams', () => {
    const pr = pullRequest({
      requested_reviewers: [user('waiting')],
      requested_teams: [{slug: 'design-engineering'}, {slug: 'app-frontend'}],
    });
    assert.deepEqual(card(renderMessage(pr)).status, [
      ':hourglass:',
      ':hourglass:',
      'waiting',
    ]);
  });

  it('goes back to bold when someone is asked again after requesting changes', () => {
    const pr = pullRequest({requested_reviewers: [user('blocker'), user('waiting')]});
    const {title, status} = card(
      renderMessage(pr, [
        review('approver', 'APPROVED'),
        review('blocker', 'CHANGES_REQUESTED'),
      ])
    );
    assert.equal(title, `*${TITLE}*`);
    assert.deepEqual(status, [
      ':github-blocked:',
      ':github-approved:',
      'approver',
      ' ',
      ':hourglass:',
      'blocker',
      'waiting',
    ]);
  });

  it('drops requested reviewers once the PR is finished', () => {
    const pr = pullRequest({state: 'closed', requested_reviewers: [user('waiting')]});
    assert.deepEqual(card(renderMessage(pr)).status, [':github-closed:']);
  });

  // the status, then the approved emoji and 9 avatars
  it('keeps the reviewers within the 10 elements Slack allows', () => {
    const reviews = Array.from({length: 12}, (_, i) => review(`r${i}`, 'APPROVED'));
    assert.equal(card(renderMessage(pullRequest(), reviews)).status.length, 11);
  });

  it('keeps the label within the 150 characters Slack allows', () => {
    const {layout} = card(renderMessage(pullRequest({title: 'x'.repeat(200)}), []));
    assert.equal(layout.label.length, 150);
  });
});

describe('Junior PRs', () => {
  const junior = {...user('sentry-junior[bot]'), type: 'Bot'};
  const attributed = (via: string) =>
    pullRequest({
      user: junior,
      body: `Fixes a thing.\n\n<!-- junior-request-attribution:start -->\n${via}\n<!-- junior-request-attribution:end -->\n`,
    });

  for (const via of ['via @natemoo-re.', 'via **nate**, @natemoo-re.']) {
    it(`shows the requester's avatar, then Junior's, for "${via}"`, () => {
      assert.deepEqual(card(renderMessage(attributed(via), [])).author, [
        'natemoo-re',
        'sentry-junior[bot]',
        `natemoo-re · sentry#7`,
      ]);
      assert.equal(
        requesterOf(attributed(via))!.user!.avatar_url,
        'https://github.com/natemoo-re.png?size=48'
      );
    });
  }

  it("shows only Junior's avatar when Junior doesn't know the requester's GitHub account", () => {
    assert.deepEqual(card(renderMessage(attributed('via **jbx**.'), [])).author, [
      'sentry-junior[bot]',
      `jbx · sentry#7`,
    ]);
  });

  it("doesn't count Junior's own reviews", () => {
    const message = renderMessage(attributed('via @natemoo-re.'), [
      review('sentry-junior[bot]', 'COMMENTED'),
    ]);
    assert.equal(card(message).title, `*${TITLE}*`);
  });

  it("doesn't count the requester's approval", () => {
    const pr = attributed('via @natemoo-re.');
    const {title, status} = card(renderMessage(pr, [review('natemoo-re', 'APPROVED')]));
    assert.equal(title, `*${TITLE}*`);
    assert.deepEqual(status, [':hourglass:']);
  });

  it("escapes a requester's name", () => {
    const {author} = card(renderMessage(attributed('via **<!here>**.')));
    assert.equal(author.at(-1), '&lt;!here&gt; · sentry#7');
  });

  it('ignores attribution on a PR a person opened', () => {
    const pr = {...attributed('via @someone.'), user: user('author')};
    assert.equal(requesterOf(pr), null);
  });

  it('falls back to the assignee when Junior names the requester without a GitHub account', () => {
    const pr = {...attributed('via **alberto**.'), assignees: [user('dashed')]};
    assert.deepEqual(card(renderMessage(pr, [])).author, [
      'dashed',
      'sentry-junior[bot]',
      `alberto · sentry#7`,
    ]);
  });

  it("shows an automation's assignee via Junior", () => {
    const pr = pullRequest({user: junior, assignees: [user('billyvg')]});
    assert.deepEqual(requesterOf(pr), {name: 'billyvg', user: user('billyvg')});
  });

  it('ignores bots other than Junior', () => {
    const pr = {
      ...attributed('via @someone.'),
      user: {...user('dependabot[bot]'), type: 'Bot'},
    };
    assert.equal(requesterOf(pr), null);
  });

  it('ignores an empty or unclosed attribution', () => {
    assert.equal(requesterOf(attributed('via nobody.')), null);
    assert.equal(
      requesterOf(
        pullRequest({
          user: junior,
          body: '<!-- junior-request-attribution:start -->\nvia @x.',
        })
      ),
      null
    );
  });
});

describe('currentReviews', () => {
  it("skips bots' reviews", () => {
    const warden = {
      state: 'COMMENTED' as const,
      user: {...user('sentry-warden[bot]'), type: 'Bot'},
    };
    assert.equal(currentReviews([warden], ['author']).size, 0);
  });

  const states = (reviews: Review[]) =>
    Object.fromEntries(
      [...currentReviews(reviews, ['author'])].map(([login, {state}]) => [login, state])
    );

  it('keeps an approval through later comments', () => {
    assert.deepEqual(states([review('a', 'APPROVED'), review('a', 'COMMENTED')]), {
      a: 'approved',
    });
  });

  it('lets a later review replace an earlier one', () => {
    assert.deepEqual(
      states([review('a', 'CHANGES_REQUESTED'), review('a', 'APPROVED')]),
      {a: 'approved'}
    );
  });

  it('turns a dismissed review into a comment', () => {
    assert.deepEqual(states([review('a', 'APPROVED'), review('a', 'DISMISSED')]), {
      a: 'commented',
    });
  });

  it('skips the author, pending reviews, and deleted users', () => {
    assert.deepEqual(
      states([
        review('author', 'COMMENTED'),
        review('a', 'PENDING'),
        {state: 'APPROVED', user: null},
      ]),
      {}
    );
  });
});

describe('stacks', () => {
  async function detailLine(pr: PullRequest, pulls: Array<[string, string]>) {
    const {args: a, calls} = args({pr, pulls, labels: [REVIEW_LABEL]});
    await postDesignEngineeringReview(a);
    return card(calls[0]!.body as {blocks: unknown[]}).author.at(-1)!;
  }

  it('shows nothing for a PR on the default branch with nothing on top', async () => {
    assert.doesNotMatch(await detailLine(pullRequest(), []), /github-stack/);
  });

  it('counts the PRs below, not above', async () => {
    const pr = pullRequest({base: branch('stack/2'), head: branch('stack/3')});
    const line = await detailLine(pr, [
      ['master', 'stack/1'],
      ['stack/1', 'stack/2'],
      ['stack/3', 'stack/4'],
      ['master', 'unrelated'],
    ]);
    assert.match(line, / · :github-stack: 3$/);
  });

  it("doesn't mark the bottom of a stack", async () => {
    const line = await detailLine(pullRequest(), [['author/thing', 'stack/2']]);
    assert.doesNotMatch(line, /github-stack/);
  });

  it('skips the stack once the PR is finished', async () => {
    const pr = pullRequest({state: 'closed', base: branch('stack/1')});
    assert.doesNotMatch(await detailLine(pr, [['master', 'stack/1']]), /github-stack/);
  });
});

describe('postDesignEngineeringReview', () => {
  it("posts the rendered card and records the message's timestamp", async () => {
    const reviews = [review('a', 'APPROVED')];
    const {
      args: a,
      calls,
      addedLabels,
      recorded,
    } = args({labels: [REVIEW_LABEL], reviews});
    await postDesignEngineeringReview(a);
    assert.equal(recorded(), TS);
    assert.equal(calls.length, 1);
    assert.equal(calls[0]!.method, 'chat.postMessage');
    assert.equal(calls[0]!.httpMethod, 'POST');
    assert.equal(calls[0]!.authorization, `Bearer ${TOKEN}`);
    assert.deepEqual(calls[0]!.body, {
      channel: CHANNEL,
      ...JSON.parse(JSON.stringify(renderMessage(pullRequest(), reviews))),
      unfurl_links: false,
      unfurl_media: false,
    });
    assert.deepEqual(addedLabels, []);
  });

  for (const action of ['review_requested', 'ready_for_review']) {
    it(`posts and labels an unlabeled PR on ${action}`, async () => {
      const {args: a, calls, addedLabels} = args({action});
      await postDesignEngineeringReview(a);
      assert.deepEqual(
        calls.map(({method}) => method),
        ['chat.postMessage']
      );
      assert.deepEqual(addedLabels, [[REVIEW_LABEL]]);
    });

    it(`skips an already labeled PR on ${action}`, async () => {
      const {args: a, calls, addedLabels} = args({action, labels: [REVIEW_LABEL]});
      await postDesignEngineeringReview(a);
      assert.deepEqual(calls, []);
      assert.deepEqual(addedLabels, []);
    });
  }

  const requested = (created_at: string) => ({
    event: 'review_requested',
    created_at,
    requested_team: {slug: 'design-engineering'},
  });
  const ready = {event: 'ready_for_review', created_at: '2026-01-02T03:00:00Z'};
  const approved = [review('a', 'APPROVED')];

  it('skips an approved PR marked ready, and the team request that comes with it', async () => {
    for (const action of ['ready_for_review', 'review_requested']) {
      const events = [ready, requested('2026-01-02T03:00:01Z')];
      const {
        args: a,
        calls,
        addedLabels,
        recorded,
      } = args({action, events, reviews: approved});
      await postDesignEngineeringReview(a);
      assert.deepEqual(calls, []);
      assert.deepEqual(addedLabels, []);
      assert.equal(recorded(), null);
    }
  });

  it('posts an approved PR when someone asks design engineering', async () => {
    const events = [ready, requested('2026-01-02T04:00:00Z')];
    const {args: a, calls} = args({
      action: 'review_requested',
      events,
      reviews: approved,
    });
    await postDesignEngineeringReview(a);
    assert.equal(calls[0]!.method, 'chat.postMessage');
  });

  it('posts an approved PR when someone adds the label', async () => {
    const {args: a, calls} = args({reviews: [review('a', 'APPROVED')]});
    await postDesignEngineeringReview(a);
    assert.equal(calls[0]!.method, 'chat.postMessage');
  });

  it('fails without a token and posts nothing', async () => {
    const {args: a, calls} = args({token: ''});
    await assert.rejects(
      postDesignEngineeringReview(a),
      /DESIGN_ENG_REVIEW_SLACK_BOT_TOKEN is not set/
    );
    assert.deepEqual(calls, []);
  });

  it('fails on ok:false and leaves the PR unlabeled', async () => {
    const {args: a, addedLabels} = args({
      action: 'review_requested',
      handler: () => ({ok: false, error: 'not_in_channel'}),
    });
    await assert.rejects(
      postDesignEngineeringReview(a),
      /chat\.postMessage failed: not_in_channel/
    );
    assert.deepEqual(addedLabels, []);
  });
});

describe('findPostRun', () => {
  const WORKFLOW = '.github/workflows/design-engineering-review-slack.yml';

  it("finds the newest run of this workflow's post", async () => {
    const {args: a} = args({
      artifacts: [
        {event: 'pull_request_target', path: WORKFLOW, expired: true},
        {event: 'pull_request_target', path: WORKFLOW},
      ],
    });
    assert.equal(await findPostRun(a), 2);
  });

  it("ignores another workflow's artifact, or a PR's own run of this one", async () => {
    const {args: a} = args({
      artifacts: [
        {event: 'pull_request', path: WORKFLOW},
        {event: 'pull_request_target', path: '.github/workflows/other.yml'},
      ],
    });
    assert.equal(await findPostRun(a), null);
  });
});

describe('updateDesignEngineeringReviewStatus', () => {
  const merged = pullRequest({state: 'closed', merged: true});

  it('re-renders the message from the PR as it is now', async () => {
    const reviews = [review('a', 'APPROVED')];
    // a review event's PR, which is missing fields and out of date
    const {args: a, calls} = args({action: 'submitted', pr: merged, reviews, ts: TS});
    await updateDesignEngineeringReviewStatus(a);
    assert.deepEqual(
      calls.map(({method, body}) => ({method, body})),
      [
        {
          method: 'chat.update',
          body: {
            channel: CHANNEL,
            ts: TS,
            ...JSON.parse(JSON.stringify(renderMessage(merged, reviews))),
          },
        },
      ]
    );
  });

  it('logs and skips a deleted message', async () => {
    const {args: a, info} = args({
      ts: TS,
      handler: () => ({ok: false, error: 'message_not_found'}),
    });
    await updateDesignEngineeringReviewStatus(a);
    assert.match(info.at(-1)!, /was deleted/);
  });

  it('fails on any other Slack error', async () => {
    const {args: a} = args({
      ts: TS,
      handler: () => ({ok: false, error: 'not_in_channel'}),
    });
    await assert.rejects(updateDesignEngineeringReviewStatus(a), /not_in_channel/);
  });

  it("refuses what isn't a message timestamp", async () => {
    const {args: a, calls} = args({ts: 'C123'});
    await assert.rejects(
      updateDesignEngineeringReviewStatus(a),
      /isn't a Slack message timestamp/
    );
    assert.deepEqual(calls, []);
  });

  it('fails without a token and calls nothing', async () => {
    const {args: a, calls} = args({token: '', ts: TS});
    await assert.rejects(
      updateDesignEngineeringReviewStatus(a),
      /DESIGN_ENG_REVIEW_SLACK_BOT_TOKEN is not set/
    );
    assert.deepEqual(calls, []);
  });
});
