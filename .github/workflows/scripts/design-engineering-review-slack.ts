/**
 * Posts a PR to the design-engineering team's Slack channel when the team is
 * asked to review it: either through the review label, which works on drafts
 * without notifying every CODEOWNERS team, or by requesting the team as a
 * reviewer on a PR that is ready for review.
 *
 * The label also records that the PR was posted. A review request adds it after
 * posting, so a PR is posted once however many review events it gets.
 *
 * The message reads like GitHub's Slack review request. Once posted, it shows
 * when the PR is ready for review, approved, merged, or closed. Each message
 * carries Slack message metadata with the PR number, which is how a status
 * update finds it again.
 *
 * Invoked via actions/github-script from
 * `.github/workflows/design-engineering-review-slack.yml`, which only runs it
 * for the events above.
 */

export const REVIEW_LABEL = 'Trigger: Design Engineering review';
export const METADATA_EVENT_TYPE = 'design_engineering_review';

const SLACK_API = 'https://slack.com/api';
const STATUS_SEPARATOR = ' · ';

interface Repo {
  owner: string;
  repo: string;
}

interface Core {
  info: (message: string) => void;
}

interface PullRequest {
  created_at: string;
  draft: boolean;
  html_url: string;
  merged: boolean;
  number: number;
  title: string;
  user: {login: string};
}

interface SlackConfig {
  channel: string | undefined;
  token: string | undefined;
  fetch?: typeof globalThis.fetch;
}

interface SlackMessage {
  text: string;
  ts: string;
  metadata?: {event_payload?: {pr?: unknown}; event_type?: string};
}

/**
 * The subset of the actions/github-script arguments we use, typed locally
 * because @actions/github isn't a repo dependency.
 */
export interface PostArgs extends SlackConfig {
  context: {
    payload: {action: string; pull_request: PullRequest; sender: {login: string}};
    repo: Repo;
  };
  core: Core;
  github: {
    rest: {
      issues: {
        addLabels: (
          params: Repo & {issue_number: number; labels: string[]}
        ) => Promise<unknown>;
        listLabelsOnIssue: (
          params: Repo & {issue_number: number}
        ) => Promise<{data: Array<{name: string}>}>;
      };
    };
  };
}

export interface StatusArgs extends SlackConfig {
  context: {
    eventName: string;
    payload: {
      action: string;
      pull_request: PullRequest;
      review?: {state: string; user: {login: string}};
    };
  };
  core: Core;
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
    // write methods take JSON bodies
    post: <T = unknown>(method: string, body: Record<string, unknown>) =>
      call<T>(method, {
        method: 'POST',
        headers: {...headers, 'Content-Type': 'application/json; charset=utf-8'},
        body: JSON.stringify({channel, ...body}),
      }),
    // read methods only take form or query arguments
    get: <T = unknown>(method: string, query: Record<string, string>) =>
      call<T>(
        method,
        {method: 'GET', headers},
        `?${new URLSearchParams({channel, ...query})}`
      ),
  };
}

function escapeSlackText(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function metadataFor(pr: PullRequest) {
  return {event_type: METADATA_EVENT_TYPE, event_payload: {pr: pr.number}};
}

export async function postDesignEngineeringReview({
  context,
  core,
  github,
  ...slackConfig
}: PostArgs): Promise<void> {
  const slack = slackClient(slackConfig);
  const pr = context.payload.pull_request;
  const params = {...context.repo, issue_number: pr.number};
  const fromReviewRequest = context.payload.action !== 'labeled';

  if (fromReviewRequest) {
    // the event payload's labels can predate an earlier run's label
    const {data: labels} = await github.rest.issues.listLabelsOnIssue(params);
    if (labels.some(({name}) => name === REVIEW_LABEL)) {
      core.info(`${pr.html_url} was already posted to design engineering.`);
      return;
    }
  }

  // reads like GitHub's own Slack notification
  const text = `_${context.payload.sender.login} requested your team's review on [${
    context.repo.repo
  }#${pr.number}] <${pr.html_url}|${escapeSlackText(pr.title)}>${pr.draft ? ' (draft)' : ''}_`;

  await slack.post('chat.postMessage', {
    text,
    metadata: metadataFor(pr),
    unfurl_links: false,
  });

  if (fromReviewRequest) {
    // GITHUB_TOKEN events don't start workflows, so this doesn't post it again
    await github.rest.issues.addLabels({...params, labels: [REVIEW_LABEL]});
  }

  core.info(`Asked design engineering to review ${pr.html_url}.`);
}

interface Status {
  strike: boolean;
  emoji?: string;
  line?: string;
}

function statusFor({eventName, payload}: StatusArgs['context']): Status | null {
  // only flips the draft tag, which every update does
  if (eventName === 'pull_request_target' && payload.action === 'ready_for_review') {
    return {strike: false};
  }
  if (eventName === 'pull_request_target' && payload.action === 'closed') {
    return payload.pull_request.merged
      ? {line: 'Merged', emoji: 'large_purple_circle', strike: true}
      : {line: 'Closed', emoji: 'x', strike: true};
  }
  if (eventName === 'pull_request_review' && payload.review?.state === 'approved') {
    return {
      line: `Approved by @${payload.review.user.login}`,
      emoji: 'white_check_mark',
      strike: false,
    };
  }
  return null;
}

export async function updateDesignEngineeringReviewStatus({
  context,
  core,
  ...slackConfig
}: StatusArgs): Promise<void> {
  const slack = slackClient(slackConfig);
  const pr = context.payload.pull_request;
  const status = statusFor(context);
  if (!status) {
    core.info(`${context.eventName} ${context.payload.action} has no status to show.`);
    return;
  }

  const oldest = String(Math.floor(new Date(pr.created_at).getTime() / 1000));
  let message: SlackMessage | undefined;
  let cursor = '';
  do {
    const page = await slack.get<{
      messages: SlackMessage[];
      response_metadata?: {next_cursor?: string};
    }>('conversations.history', {
      oldest,
      include_all_metadata: 'true',
      limit: '200',
      ...(cursor ? {cursor} : {}),
    });
    message = page.messages.find(
      ({metadata}) =>
        metadata?.event_type === METADATA_EVENT_TYPE &&
        metadata.event_payload?.pr === pr.number
    );
    cursor = page.response_metadata?.next_cursor ?? '';
  } while (!message && cursor);

  if (!message) {
    // posted before messages carried metadata, or never posted
    core.info(`No design engineering Slack message found for ${pr.html_url}.`);
    return;
  }

  // the posted sentence ends at the first status after the PR link, which can't
  // contain `>` because the title is escaped
  const linkEnd = message.text.indexOf('>') + 1;
  const statusStart = message.text.indexOf(STATUS_SEPARATOR, linkEnd);
  const end = statusStart === -1 ? message.text.length : statusStart;
  let sentence = message.text.slice(0, end);
  const statuses = message.text.slice(end);
  // the draft tag is from posting time
  if (!pr.draft) {
    sentence = `${sentence.slice(0, linkEnd)}${sentence.slice(linkEnd).replace(' (draft)', ' (ready)')}`;
  }
  // a finished PR's sentence is struck through
  if (status.strike && !sentence.startsWith('~')) {
    sentence = `~${sentence}~`;
  }
  let text = `${sentence}${statuses}`;
  // a rerun shouldn't add the same status twice
  if (status.line && !statuses.split(STATUS_SEPARATOR).includes(status.line)) {
    text += `${STATUS_SEPARATOR}${status.line}`;
  }
  if (text !== message.text) {
    await slack.post('chat.update', {ts: message.ts, text, metadata: metadataFor(pr)});
  }

  if (status.emoji) {
    try {
      await slack.post('reactions.add', {timestamp: message.ts, name: status.emoji});
    } catch (error) {
      if (!(error instanceof SlackError && error.code === 'already_reacted')) {
        throw error;
      }
    }
  }

  core.info(`Updated the design engineering Slack message for ${pr.html_url}.`);
}
