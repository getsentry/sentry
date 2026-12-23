/**
 * Posts a PR to the design-engineering team's Slack channel when the team is
 * asked to review it: either through the review label, which works on drafts
 * without notifying every CODEOWNERS team, or by requesting the team as a
 * reviewer on a PR that is ready for review.
 *
 * The label also records that the PR was posted. A review request adds it after
 * posting, so a PR is posted once however many review events it gets.
 *
 * Each post is a live, two-line card for the PR: its title and status, then
 * who opened it and who reviewed it. Every update re-renders the whole card
 * from the PR and its reviews, so it always shows the PR's current state. The
 * post writes the Slack message's timestamp to `messageDir`, which the workflow
 * uploads as an artifact of its run: that's how an update finds the message.
 *
 * Invoked via actions/github-script from
 * `.github/workflows/design-engineering-review-slack.yml`, which only runs it
 * for the events above.
 */
import {mkdir, readFile, writeFile} from 'node:fs/promises';

export const REVIEW_LABEL = 'Trigger: Design Engineering review';
// the artifact the post uploads, named by the workflow too
export const messageArtifact = (pr: number) => `design-engineering-review-slack-${pr}`;
// the only run trusted to upload it: a fork's pull_request run uploads to this
// repository too, under any name, but only this workflow's
// pull_request_target runs use the default branch's copy
const WORKFLOW_PATH = '.github/workflows/design-engineering-review-slack.yml';
const DESIGN_ENGINEERING = 'design-engineering';

const SLACK_API = 'https://slack.com/api';

// Slack context blocks hold at most 10 elements
const CONTEXT_MAX = 10;
// and a layout block's label at most 150 characters
const LABEL_MAX = 150;
// stops counting a stack past this many PRs, which also stops a base-branch
// cycle
const STACK_MAX = 20;

interface Repo {
  owner: string;
  repo: string;
}

interface User {
  avatar_url: string;
  login: string;
  type?: string;
}

interface Core {
  info: (message: string) => void;
}

interface Branch {
  ref: string;
  sha: string;
  repo: {default_branch: string; full_name: string} | null;
}

export interface PullRequest {
  assignees: User[];
  base: Branch;
  body: string | null;
  created_at: string;
  draft: boolean;
  head: Branch;
  html_url: string;
  merged: boolean;
  number: number;
  requested_reviewers: User[];
  requested_teams: Array<{slug: string}>;
  state: 'open' | 'closed';
  title: string;
  user: User;
}

export interface Review {
  // PENDING is a review its author hasn't submitted yet
  state: 'APPROVED' | 'CHANGES_REQUESTED' | 'COMMENTED' | 'DISMISSED' | 'PENDING';
  user: User | null;
}

interface SlackConfig {
  channel: string | undefined;
  token: string | undefined;
  fetch?: typeof globalThis.fetch;
}

/**
 * The subset of the actions/github-script arguments we use, typed locally
 * because @actions/github isn't a repo dependency.
 */
export interface Args extends SlackConfig {
  context: {payload: {action: string; pull_request: PullRequest}; repo: Repo};
  core: Core;
  github: {
    rest: {
      actions: {
        getWorkflowRun: (
          params: Repo & {run_id: number}
        ) => Promise<{data: {event: string; path: string}}>;
        listArtifactsForRepo: (
          params: Repo & {name: string; per_page: number}
        ) => Promise<{
          data: {
            artifacts: Array<{expired: boolean; workflow_run?: {id?: number} | null}>;
          };
        }>;
      };
      issues: {
        addLabels: (
          params: Repo & {issue_number: number; labels: string[]}
        ) => Promise<unknown>;
        listEvents: (
          params: Repo & {issue_number: number; per_page: number}
        ) => Promise<{
          data: Array<{
            created_at: string;
            event: string;
            requested_team?: {slug: string} | null;
          }>;
        }>;
        listLabelsOnIssue: (
          params: Repo & {issue_number: number}
        ) => Promise<{data: Array<{name: string}>}>;
      };
      pulls: {
        get: (params: Repo & {pull_number: number}) => Promise<{data: PullRequest}>;
        list: (
          params: Repo & {per_page: number; state: 'open'; base?: string; head?: string}
        ) => Promise<{data: Array<{base: {ref: string}; head: {ref: string}}>}>;
        listReviews: (
          params: Repo & {pull_number: number; per_page: number}
        ) => Promise<{data: Review[]}>;
      };
    };
  };
  // where the post writes the Slack message's timestamp, and the update reads it
  messageDir: string;
}

type GitHubArgs = Pick<Args, 'context' | 'github'>;

class SlackError extends Error {
  code: string | undefined;
  constructor(method: string, code: string | undefined) {
    super(`Slack ${method} failed: ${code}`);
    this.code = code;
  }
}

function slackClient({channel, token, fetch = globalThis.fetch}: SlackConfig) {
  if (!token) {
    throw new Error(
      'DESIGN_ENG_REVIEW_SLACK_BOT_TOKEN is not set. Add the Slack bot token as a repository secret.'
    );
  }
  if (!channel) {
    throw new Error(
      'DESIGN_ENG_REVIEW_SLACK_CHANNEL is not set. Add the Slack channel ID as a repository secret.'
    );
  }

  // Slack answers errors with HTTP 200 and `ok: false`, and an error code
  async function call<T>(method: string, init: RequestInit, query = ''): Promise<T> {
    const response = await fetch(`${SLACK_API}/${method}${query}`, init);
    if (!response.ok) {
      throw new Error(`Slack ${method} responded ${response.status}`);
    }
    const data = (await response.json()) as T & {ok: boolean; error?: string};
    if (!data.ok) {
      throw new SlackError(method, data.error);
    }
    return data;
  }

  const headers = {Authorization: `Bearer ${token}`};

  return {
    post: <T = unknown>(method: string, body: Record<string, unknown>) =>
      call<T>(method, {
        method: 'POST',
        headers: {...headers, 'Content-Type': 'application/json; charset=utf-8'},
        body: JSON.stringify({channel, ...body}),
      }),
  };
}

function escapeSlackText(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

type ReviewState = 'approved' | 'changes_requested' | 'commented';

type Status =
  | 'draft'
  | 'pending'
  | 'reviewed'
  | 'changes_requested'
  | 'approved'
  | 'merged'
  | 'closed';

// the workspace's custom GitHub status icons
const STATUSES: Record<Status, {emoji: string; label: string}> = {
  draft: {emoji: ':github-draft:', label: 'Draft'},
  pending: {emoji: ':hourglass:', label: 'Awaiting review'},
  reviewed: {emoji: ':github-replied:', label: 'Reviewed'},
  changes_requested: {emoji: ':github-blocked:', label: 'Changes requested'},
  approved: {emoji: ':github-approved:', label: 'Approved'},
  merged: {emoji: ':github-merged:', label: 'Merged'},
  closed: {emoji: ':github-closed:', label: 'Closed'},
};

/**
 * Each reviewer's current review, like GitHub's reviewer list: a comment
 * doesn't undo an approval or a change request, but a dismissal does.
 * Reviews come oldest first; reviews by `authors` don't count.
 */
export function currentReviews(
  reviews: Review[],
  authors: string[]
): Map<string, {state: ReviewState; user: User}> {
  const byLogin = new Map<string, {state: ReviewState; user: User}>();
  for (const {state, user} of reviews) {
    // bots like Warden comment on every PR, which isn't a review anyone asked for
    if (
      !user ||
      user.type === 'Bot' ||
      authors.includes(user.login) ||
      state === 'PENDING'
    ) {
      continue;
    }
    if (state === 'COMMENTED' && byLogin.has(user.login)) {
      continue;
    }
    byLogin.set(user.login, {
      state:
        state === 'APPROVED'
          ? 'approved'
          : state === 'CHANGES_REQUESTED'
            ? 'changes_requested'
            : 'commented',
      user,
    });
  }
  return byLogin;
}

function statusOf(pr: PullRequest, states: ReviewState[]): Status {
  if (pr.state === 'closed') {
    return pr.merged ? 'merged' : 'closed';
  }
  if (pr.draft) {
    return 'draft';
  }
  // one change request outweighs any approvals
  if (states.includes('changes_requested')) {
    return 'changes_requested';
  }
  if (states.includes('approved')) {
    return 'approved';
  }
  return states.length > 0 ? 'reviewed' : 'pending';
}

function avatar(user: User) {
  return {type: 'image', image_url: user.avatar_url, alt_text: user.login};
}

const JUNIOR = 'sentry-junior[bot]';
const ATTRIBUTION_START = '<!-- junior-request-attribution:start -->';
const ATTRIBUTION_END = '<!-- junior-request-attribution:end -->';

interface Requester {
  name: string;
  // only when Junior knows their GitHub account, or assigned them
  user: User | null;
}

/**
 * The person Junior opened a PR for. Junior opens PRs as its bot account and
 * credits whoever asked in a marked block of the body: `via @login.`,
 * `via **name**, @login.`, or `via **name**.` when it doesn't know their
 * GitHub account.
 */
export function requesterOf(pr: PullRequest): Requester | null {
  if (pr.user.login !== JUNIOR) {
    return null;
  }
  const body = pr.body ?? '';
  const start = body.indexOf(ATTRIBUTION_START);
  const end = body.indexOf(ATTRIBUTION_END, start);
  const attribution = start === -1 || end === -1 ? '' : body.slice(start, end);
  const login = attribution.match(/@([\w-]+)/)?.[1];
  const user = login
    ? // GitHub's avatar redirect, so no user lookup; it 404s for a renamed login
      {login, avatar_url: `https://github.com/${login}.png?size=48`}
    : // Junior assigns whoever it's working for when it knows their account,
      // which covers attributions by name and automations
      (pr.assignees[0] ?? null);
  const name = login ?? attribution.match(/\*\*([^*]+)\*\*/)?.[1] ?? user?.login;
  return name ? {name, user} : null;
}

/**
 * Who opened the PR and where it sits: the author, or the person Junior opened
 * it for followed by Junior, then the PR number and its place in a stack.
 */
function authorBlock(
  pr: PullRequest,
  repo: string,
  stack: number | null,
  requester: Requester | null
) {
  const details = [
    // Junior's avatar, after the requester's, says it's via Junior. The name
    // comes from the PR body, which anyone who can edit the PR can change
    requester ? escapeSlackText(requester.name) : pr.user.login,
    // not a bare #123456, which Slack shows as a color
    `${repo}#${pr.number}`,
    ...(stack ? [`:github-stack: ${stack}`] : []),
  ];
  return {
    type: 'context',
    elements: [
      ...(requester?.user ? [avatar(requester.user)] : []),
      avatar(pr.user),
      {type: 'mrkdwn', text: details.join(' · ')},
    ],
  };
}

/**
 * Reviewers grouped by what they did, each group labeled with the status it
 * would give the PR. Only people asked by name count as requested; teams are
 * requested automatically on nearly every PR. Someone asked again after
 * reviewing shows as requested.
 */
function reviewerGroups(
  pr: PullRequest,
  reviews: ReturnType<typeof currentReviews>
): Array<[Status, User[]]> {
  // nobody is waiting on a finished PR
  const requested = pr.state === 'open' ? pr.requested_reviewers : [];
  const inState = (target: ReviewState) =>
    [...reviews.values()]
      .filter(
        ({state, user}) =>
          state === target && !requested.some(({login}) => login === user.login)
      )
      .map(({user}) => user);
  return [
    ['approved', inState('approved')],
    ['changes_requested', inState('changes_requested')],
    ['reviewed', inState('commented')],
    ['pending', requested],
  ];
}

const context = (elements: object[]) => ({
  type: 'context',
  // Slack allows 10 elements, so a crowded review drops the last avatars
  elements: elements.slice(0, CONTEXT_MAX),
});

/** Where the PR's review stands: who reviewed it, and the status that gives it. */
export function reviewStatus(pr: PullRequest, reviews: Review[]) {
  const requester = requesterOf(pr);
  // whoever asked Junior for the PR is its author too
  const authors = [pr.user.login, ...(requester?.user ? [requester.user.login] : [])];
  const current = currentReviews(reviews, authors);
  const status = statusOf(
    pr,
    [...current.values()].map(({state}) => state)
  );
  return {requester, current, status};
}

/**
 * The whole Slack message for a PR, a bordered card so a busy channel scans:
 * the title led by the status's emoji, then who opened it and who reviewed
 * it. Once the PR has been approved or blocked, or it's finished, the title
 * is struck through, so what still needs a look stands out.
 */
export function renderMessage(
  pr: PullRequest,
  repo: string,
  {requester, current, status}: ReturnType<typeof reviewStatus>,
  {stack = null}: {stack?: number | null} = {}
) {
  const reRequested = pr.requested_reviewers.some(({login}) => current.has(login));
  // a comment alone isn't a review anyone can act on
  const decided = [...current.values()].some(({state}) => state !== 'commented');
  // GitHub drops a team's review request once one of its members reviews, so
  // a PR the team is still requested on hasn't had its design review yet,
  // whoever else has approved it
  const needsReview =
    pr.state === 'open' &&
    (!decided ||
      reRequested ||
      pr.requested_teams.some(({slug}) => slug === DESIGN_ENGINEERING));
  const author = authorBlock(pr, repo, stack, requester);
  // who's still requested only matters until someone has reviewed it, or
  // they're asked again
  const groups = reviewerGroups(pr, current).filter(
    ([group, users]) =>
      users.length > 0 && (group !== 'pending' || current.size === 0 || reRequested)
  );
  const {emoji} = STATUSES[status];
  // each group of reviewers behind the status emoji it would give the PR
  // Slack spaces every element evenly, so a blank element between groups
  // doubles the gap and keeps each emoji with its own avatars
  const reviewers = groups.flatMap(([group, users], i) => [
    ...(i > 0 ? [{type: 'mrkdwn', text: ' '}] : []),
    {type: 'mrkdwn', text: STATUSES[group].emoji},
    ...users.map(avatar),
  ]);
  const label = `${STATUSES[status].label}: ${pr.title}`;

  return {
    // notifications and screen readers get this instead of the blocks
    text: `${STATUSES[status].label}: ${escapeSlackText(pr.title)} (${repo}#${pr.number})`,
    blocks: [
      {
        type: 'layout',
        label: label.length > LABEL_MAX ? `${label.slice(0, LABEL_MAX - 1)}…` : label,
        grid_lines: 'outer',
        rows: [
          {
            items: [
              {
                block: {
                  type: 'rich_text',
                  elements: [
                    {
                      type: 'rich_text_section',
                      elements: [
                        // the status's emoji leads the title, so a column of
                        // cards scans by status; the label and the message's
                        // text name the status for screen readers
                        {type: 'emoji', name: emoji.slice(1, -1)},
                        {type: 'text', text: ' '},
                        {
                          type: 'link',
                          url: pr.html_url,
                          text: pr.title,
                          style: needsReview ? {bold: true} : {strike: true},
                        },
                      ],
                    },
                  ],
                },
              },
            ],
          },
          {
            items: [
              {block: author, width: 'wide'},
              // a context block can't be empty
              ...(reviewers.length > 0
                ? [{block: context(reviewers), horizontal_alignment: 'end'}]
                : []),
            ],
          },
        ],
        // what clients without layout blocks show instead
        fallback: [
          {
            type: 'section',
            text: {
              type: 'mrkdwn',
              text: `${emoji} ${
                needsReview
                  ? `*<${pr.html_url}|${escapeSlackText(pr.title)}>*`
                  : `~<${pr.html_url}|${escapeSlackText(pr.title)}>~`
              }`,
            },
          },
          context([...author.elements, ...reviewers]),
        ],
      },
    ],
  };
}

/**
 * Where an open PR sits in a stack of PRs, each based on the branch of the one
 * below it, counting the open PRs down to the default branch. Null for a PR
 * based on the default branch. Not the stack's size: opening a PR on top
 * doesn't update the cards below.
 */
async function stackOf(
  pr: PullRequest,
  {context, github}: GitHubArgs
): Promise<number | null> {
  if (pr.state !== 'open') {
    return null;
  }
  let below = 0;
  let base = pr.base.ref;
  while (base !== pr.base.repo?.default_branch && below < STACK_MAX) {
    // follows the first PR, so a branching stack counts one line of it
    const {data} = await github.rest.pulls.list({
      ...context.repo,
      state: 'open',
      per_page: 1,
      head: `${context.repo.owner}:${base}`,
    });
    if (!data[0]) {
      break;
    }
    below++;
    base = data[0].base.ref;
  }
  return below > 0 ? below + 1 : null;
}

/**
 * Whether design engineering's latest review request came within a minute of
 * the PR being marked ready, which is CODEOWNERS asking rather than a person.
 */
async function requestedOnReady(pr: PullRequest, {context, github}: GitHubArgs) {
  // ponytail: first page only, oldest first; a PR with more than 100 events
  // misses its latest ones and posts
  const {data: events} = await github.rest.issues.listEvents({
    ...context.repo,
    issue_number: pr.number,
    per_page: 100,
  });
  const ready = events.findLast(({event}) => event === 'ready_for_review');
  const requested = events.findLast(
    ({event, requested_team}) =>
      event === 'review_requested' && requested_team?.slug === DESIGN_ENGINEERING
  );
  return (
    !!ready &&
    !!requested &&
    Math.abs(Date.parse(requested.created_at) - Date.parse(ready.created_at)) < 60_000
  );
}

async function render(pr: PullRequest, args: Args) {
  const {context, github} = args;
  const [{data: reviews}, stack] = await Promise.all([
    // first page only; a PR with more than 100 reviews loses the newest
    github.rest.pulls.listReviews({
      ...context.repo,
      pull_number: pr.number,
      per_page: 100,
    }),
    stackOf(pr, args),
  ]);
  const review = reviewStatus(pr, reviews);
  return {
    status: review.status,
    message: renderMessage(pr, context.repo.repo, review, {stack}),
  };
}

const messageFile = (dir: string) => `${dir}/ts`;

/**
 * Posts the PR, and writes the Slack message's timestamp to `messageDir` for
 * the workflow to upload.
 */
export async function postDesignEngineeringReview(args: Args): Promise<void> {
  const {context, core, github} = args;
  const {action} = context.payload;
  const slack = slackClient(args);
  const pr = context.payload.pull_request;
  const params = {...context.repo, issue_number: pr.number};
  const fromReviewRequest = action !== 'labeled';

  if (fromReviewRequest) {
    // the event payload's labels can predate an earlier run's label
    const {data: labels} = await github.rest.issues.listLabelsOnIssue(params);
    if (labels.some(({name}) => name === REVIEW_LABEL)) {
      core.info(`${pr.html_url} was already posted to design engineering.`);
      return;
    }
  }

  const {status, message} = await render(pr, args);
  // marking a PR ready requests CODEOWNERS teams, design engineering among
  // them, on PRs that were already approved as drafts. A person asking the
  // team still posts
  if (
    status === 'approved' &&
    (action === 'ready_for_review' ||
      (action === 'review_requested' && (await requestedOnReady(pr, args))))
  ) {
    core.info(`${pr.html_url} is already approved, so it wasn't posted.`);
    return;
  }

  const {ts} = await slack.post<{ts: string}>('chat.postMessage', {
    ...message,
    unfurl_links: false,
    unfurl_media: false,
  });

  if (fromReviewRequest) {
    // GITHUB_TOKEN events don't start workflows, so this doesn't post it again
    await github.rest.issues.addLabels({...params, labels: [REVIEW_LABEL]});
  }

  await mkdir(args.messageDir, {recursive: true});
  await writeFile(messageFile(args.messageDir), ts);
  core.info(`Asked design engineering to review ${pr.html_url}.`);
}

/**
 * The run that posted the PR, whose artifact has the Slack message's
 * timestamp, or null for a PR posted before posts uploaded one.
 */
export async function findPostRun({context, github}: GitHubArgs): Promise<number | null> {
  const {data} = await github.rest.actions.listArtifactsForRepo({
    ...context.repo,
    name: messageArtifact(context.payload.pull_request.number),
    per_page: 20,
  });
  // newest first
  for (const {expired, workflow_run} of data.artifacts) {
    const runId = workflow_run?.id;
    if (expired || !runId) {
      continue;
    }
    const {data: run} = await github.rest.actions.getWorkflowRun({
      ...context.repo,
      run_id: runId,
    });
    if (run.event === 'pull_request_target' && run.path === WORKFLOW_PATH) {
      return runId;
    }
  }
  return null;
}

/**
 * Re-renders the PR's Slack card, the message whose timestamp is in
 * `messageDir`, from its current state.
 */
export async function updateDesignEngineeringReviewStatus(args: Args): Promise<void> {
  const {context, core, github} = args;
  const slack = slackClient(args);
  const ts = await readFile(messageFile(args.messageDir), 'utf8');
  if (!/^\d+\.\d+$/.test(ts)) {
    throw new Error(`${JSON.stringify(ts)} isn't a Slack message timestamp.`);
  }

  const {data: pr} = await github.rest.pulls.get({
    ...context.repo,
    pull_number: context.payload.pull_request.number,
  });

  // a review event's PR leaves out fields the card needs, so the card uses
  // the PR as it is now
  const {message} = await render(pr, args);
  try {
    await slack.post('chat.update', {ts, ...message});
  } catch (error) {
    // someone deleted the message; failing every later event wouldn't bring it back
    if (error instanceof SlackError && error.code === 'message_not_found') {
      core.info(`The design engineering Slack message for ${pr.html_url} was deleted.`);
      return;
    }
    throw error;
  }

  core.info(`Updated the design engineering Slack message for ${pr.html_url}.`);
}
