/**
 * Posts a PR to the design-engineering team's Slack channel, so the team can
 * be asked to review a draft or agent PR without requesting reviewers, which
 * would notify every CODEOWNERS team.
 *
 * A PR is posted when it gets the review label, or when a Junior PR that a
 * design engineer asked for is ready for review. Junior opens PRs as its bot
 * and assigns them to the person who asked, so the assignee is the author.
 *
 * The webhook is a Slack Workflow Builder trigger. Each key of the payload is
 * a variable of that workflow, so they must stay strings with these names.
 *
 * Invoked via actions/github-script from
 * `.github/workflows/design-engineering-review-slack.yml`.
 */

export const REVIEW_LABEL = 'Trigger: Design Engineering review';
export const JUNIOR_LOGIN = 'sentry-junior[bot]';
export const DESIGN_ENGINEERS = ['Jesse-Box', 'natemoo-re', 'priscilawebdev', 'TkDodo'];

interface User {
  login: string;
}

/**
 * The subset of the actions/github-script arguments we use, typed locally
 * because @actions/github isn't a repo dependency.
 */
export interface PostArgs {
  context: {
    payload: {
      action: string;
      pull_request: {
        assignees: User[];
        draft: boolean;
        html_url: string;
        labels: Array<{name: string}>;
        title: string;
        user: User;
      };
      sender: User;
      assignee?: User;
      label?: {name: string};
    };
  };
  core: {info: (message: string) => void};
  webhookUrl: string | undefined;
  fetch?: typeof globalThis.fetch;
}

/**
 * Returns the login to post as the PR's author, or null when the event
 * doesn't ask design engineering for a review.
 */
function reviewAuthor(payload: PostArgs['context']['payload']): string | null {
  const pr = payload.pull_request;
  if (payload.action === 'labeled') {
    return payload.label?.name === REVIEW_LABEL ? pr.user.login : null;
  }

  if (pr.user.login !== JUNIOR_LOGIN || pr.draft) {
    return null;
  }
  // The label already posted this PR.
  if (pr.labels.some(label => label.name === REVIEW_LABEL)) {
    return null;
  }
  // Only the new assignee, so assigning someone else doesn't post it again.
  const candidates =
    payload.action === 'assigned'
      ? [payload.assignee?.login]
      : pr.assignees.map(assignee => assignee.login);
  return candidates.find(login => login && DESIGN_ENGINEERS.includes(login)) ?? null;
}

export async function postDesignEngineeringReview({
  context,
  core,
  webhookUrl,
  fetch = globalThis.fetch,
}: PostArgs): Promise<void> {
  const pr = context.payload.pull_request;
  const author = reviewAuthor(context.payload);
  if (!author) {
    core.info(`${pr.html_url} doesn't need a design engineering review.`);
    return;
  }

  if (!webhookUrl) {
    throw new Error(
      'DESIGN_ENG_REVIEW_SLACK_WEBHOOK is not set. Add the Slack Workflow Builder webhook URL as a repository secret.'
    );
  }

  const payload = {
    title: pr.title,
    url: pr.html_url,
    author,
    draft: pr.draft ? 'yes' : 'no',
    labeled_by: context.payload.sender.login,
  };

  const response = await fetch(webhookUrl, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new Error(
      `Slack webhook responded ${response.status}: ${await response.text()}`
    );
  }

  core.info(`Asked design engineering to review ${pr.html_url}.`);
}
