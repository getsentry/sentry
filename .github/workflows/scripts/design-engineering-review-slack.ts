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
 * post uploads the Slack message's timestamp as an artifact of its run, which
 * is how an update finds the message again.
 *
 * Invoked via actions/github-script from
 * `.github/workflows/design-engineering-review-slack.yml`, which only runs it
 * for the events above.
 */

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
// stops counting a stack past this many PRs each way, which also
// stops a base-branch cycle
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
  // the repository's CODEOWNERS file
  codeOwners: string;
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
        listLabelsOnIssue: (
          params: Repo & {issue_number: number}
        ) => Promise<{data: Array<{name: string}>}>;
      };
      checks: {
        listForRef: (
          params: Repo & {check_name: string; ref: string}
        ) => Promise<{data: {check_runs: Array<{output: {title: string | null}}>}}>;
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
}

class SlackError extends Error {
  code: string;

  constructor(method: string, code: string) {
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

  // Slack answers errors with HTTP 200 and `ok: false`
  async function call<T>(method: string, init: RequestInit, query = ''): Promise<T> {
    const response = await fetch(`${SLACK_API}/${method}${query}`, init);
    if (!response.ok) {
      throw new Error(`Slack ${method} responded ${response.status}`);
    }
    const data = (await response.json()) as T & {ok: boolean; error?: string};
    if (!data.ok) {
      throw new SlackError(method, String(data.error));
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
  stack: Stack | null,
  requester: Requester | null
) {
  const details = [
    // Junior's avatar, after the requester's, says it's via Junior
    requester ? requester.name : pr.user.login,
    // not a bare #123456, which Slack shows as a color
    `${repo}#${pr.number}`,
    ...(stack ? [`:github-stack: ${stack.position}/${stack.size}`] : []),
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
 * would give the PR. Only people asked by name count as requested; teams and
 * individual code owners are requested automatically on nearly every PR.
 */
function reviewerGroups(
  pr: PullRequest,
  reviews: ReturnType<typeof currentReviews>,
  codeOwners: string[]
): Array<[Status, User[]]> {
  const inState = (target: ReviewState) =>
    [...reviews.values()].filter(({state}) => state === target).map(({user}) => user);
  const requested =
    // nobody is waiting on a finished PR
    pr.state === 'open'
      ? pr.requested_reviewers.filter(
          ({login}) => !reviews.has(login) && !codeOwners.includes(login)
        )
      : [];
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
function reviewStatus(pr: PullRequest, reviews: Review[], lowImpact: boolean) {
  const requester = requesterOf(pr);
  // Heimdall lets the person who asked Junior for a low impact PR approve it;
  // a high impact one needs someone else
  const authors = [
    pr.user.login,
    ...(requester?.user && !lowImpact ? [requester.user.login] : []),
  ];
  const current = currentReviews(reviews, authors);
  const status = statusOf(
    pr,
    [...current.values()].map(({state}) => state)
  );
  return {requester, current, status};
}

/**
 * The whole Slack message for a PR, a bordered card so a busy channel scans:
 * the title with the status in the top right corner, then who opened it and
 * who reviewed it. Once the PR has been reviewed, or it's finished, the
 * title is struck through, so what still needs a look stands out.
 */
export function renderMessage(
  pr: PullRequest,
  repo: string,
  reviews: Review[],
  {
    codeOwners = [],
    lowImpact = false,
    stack = null,
  }: {codeOwners?: string[]; lowImpact?: boolean; stack?: Stack | null} = {}
) {
  const {requester, current, status} = reviewStatus(pr, reviews, lowImpact);
  // GitHub drops a team's review request once one of its members reviews, so
  // a PR the team is still requested on hasn't had its design review yet,
  // whoever else has approved it
  const needsReview =
    status === 'draft' ||
    status === 'pending' ||
    (pr.state === 'open' &&
      pr.requested_teams.some(({slug}) => slug === DESIGN_ENGINEERING));
  const author = authorBlock(pr, repo, stack, requester);
  // who's still requested only matters until someone has reviewed it
  const groups = reviewerGroups(pr, current, codeOwners).filter(
    ([group, users]) => users.length > 0 && (group !== 'pending' || current.size === 0)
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
 * The people CODEOWNERS names directly, as GitHub logins. Teams are left out:
 * they're never shown.
 */
export function individualCodeOwners(codeOwners: string): string[] {
  const logins = codeOwners
    .split('\n')
    .filter(line => !line.trimStart().startsWith('#'))
    .flatMap(line =>
      [...line.matchAll(/@([\w-]+)(?![\w/-])/g)].flatMap(([, login]) => login ?? [])
    );
  return [...new Set(logins)];
}

export interface Stack {
  position: number;
  size: number;
}

/**
 * Where an open PR sits in a stack of PRs, each based on the branch of the one
 * below it: the open PRs down to the default branch, and up through the PRs
 * based on this one's branch. Null for a PR that isn't stacked.
 */
async function stackOf({context, github}: Args): Promise<Stack | null> {
  const pr = context.payload.pull_request;
  if (pr.state !== 'open') {
    return null;
  }
  // follows the first PR at each step, so a branching stack counts one line of it
  const first = async (filter: {base: string} | {head: string}) => {
    const {data} = await github.rest.pulls.list({
      ...context.repo,
      state: 'open',
      per_page: 1,
      ...filter,
    });
    return data[0];
  };

  let below = 0;
  let base = pr.base.ref;
  while (base !== pr.base.repo?.default_branch && below < STACK_MAX) {
    const parent = await first({head: `${context.repo.owner}:${base}`});
    if (!parent) {
      break;
    }
    below++;
    base = parent.base.ref;
  }

  // a fork's branch names can match this repo's branches, which aren't its stack
  let above = 0;
  let head = pr.head.repo?.full_name === pr.base.repo?.full_name ? pr.head.ref : null;
  while (head && above < STACK_MAX) {
    const child = await first({base: head});
    if (!child) {
      break;
    }
    above++;
    head = child.head.ref;
  }

  return below + above > 0 ? {position: below + 1, size: below + above + 1} : null;
}

/**
 * Whether Heimdall rated the PR's latest commit low impact, which one approval
 * from anyone covers. Until its check runs, a PR counts as high impact.
 */
async function isLowImpact({context, github}: Args): Promise<boolean> {
  const {data} = await github.rest.checks.listForRef({
    ...context.repo,
    ref: context.payload.pull_request.head.sha,
    check_name: 'Heimdall PR risk',
  });
  return data.check_runs[0]?.output.title?.startsWith('Low impact') ?? false;
}

async function render(args: Args) {
  const {context, github} = args;
  const pr = context.payload.pull_request;
  const [{data: reviews}, stack, lowImpact] = await Promise.all([
    // first page only; a PR with more than 100 reviews loses the newest
    github.rest.pulls.listReviews({
      ...context.repo,
      pull_number: pr.number,
      per_page: 100,
    }),
    stackOf(args),
    isLowImpact(args),
  ]);
  return {
    status: reviewStatus(pr, reviews, lowImpact).status,
    message: renderMessage(pr, context.repo.repo, reviews, {
      codeOwners: individualCodeOwners(args.codeOwners),
      lowImpact,
      stack,
    }),
  };
}

/**
 * Posts the PR, and returns the Slack message's timestamp, for the workflow to
 * upload, or null when it doesn't post.
 */
export async function postDesignEngineeringReview(args: Args): Promise<string | null> {
  const {context, core, github} = args;
  const slack = slackClient(args);
  const pr = context.payload.pull_request;
  const params = {...context.repo, issue_number: pr.number};
  const fromReviewRequest = context.payload.action !== 'labeled';

  if (fromReviewRequest) {
    // the event payload's labels can predate an earlier run's label
    const {data: labels} = await github.rest.issues.listLabelsOnIssue(params);
    if (labels.some(({name}) => name === REVIEW_LABEL)) {
      core.info(`${pr.html_url} was already posted to design engineering.`);
      return null;
    }
  }

  const {status, message} = await render(args);
  // marking a PR ready requests CODEOWNERS teams, design engineering among
  // them, on PRs that were already approved as drafts
  if (fromReviewRequest && status === 'approved') {
    core.info(`${pr.html_url} is already approved, so it wasn't posted.`);
    return null;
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

  core.info(`Asked design engineering to review ${pr.html_url}.`);
  return ts;
}

/**
 * The run that posted the PR, whose artifact has the Slack message's
 * timestamp, or null for a PR posted before posts uploaded one.
 */
export async function findPostRun({context, github}: Args): Promise<number | null> {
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

/** Re-renders the PR's Slack card, the message at `ts`, from its current state. */
export async function updateDesignEngineeringReviewStatus(
  args: Args,
  ts: string
): Promise<void> {
  const {context, core, github} = args;
  const slack = slackClient(args);
  if (!/^\d+\.\d+$/.test(ts)) {
    throw new Error(`${JSON.stringify(ts)} isn't a Slack message timestamp.`);
  }

  const {data: pr} = await github.rest.pulls.get({
    ...context.repo,
    pull_number: context.payload.pull_request.number,
  });

  // a review event's PR leaves out fields the card needs, so the card uses
  // the PR as it is now
  await slack.post('chat.update', {
    ts,
    ...(
      await render({
        ...args,
        context: {...context, payload: {...context.payload, pull_request: pr}},
      })
    ).message,
  });

  core.info(`Updated the design engineering Slack message for ${pr.html_url}.`);
}
