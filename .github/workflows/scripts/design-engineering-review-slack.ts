/**
 * Posts a PR to the design-engineering team's Slack channel when the team is
 * asked to review it: either through the review label, which works on drafts
 * without notifying every CODEOWNERS team, or by requesting the team as a
 * reviewer on a PR that is ready for review.
 *
 * The label also records that the PR was posted. A review request adds it after
 * posting, so a PR is posted once however many review events it gets.
 *
 * The webhook is a Slack Workflow Builder trigger. Each key of the payload is
 * a variable of that workflow, so they must stay strings with these names.
 *
 * Invoked via actions/github-script from
 * `.github/workflows/design-engineering-review-slack.yml`, which only runs it
 * for the events above.
 */

export const REVIEW_LABEL = 'Trigger: Design Engineering review';

interface Repo {
  owner: string;
  repo: string;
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
        draft: boolean;
        html_url: string;
        number: number;
        title: string;
        user: {login: string};
      };
      sender: {login: string};
    };
    repo: Repo;
  };
  core: {info: (message: string) => void};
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
  webhookUrl: string | undefined;
  fetch?: typeof globalThis.fetch;
}

export async function postDesignEngineeringReview({
  context,
  core,
  github,
  webhookUrl,
  fetch = globalThis.fetch,
}: PostArgs): Promise<void> {
  if (!webhookUrl) {
    throw new Error(
      'DESIGN_ENG_REVIEW_SLACK_WEBHOOK is not set. Add the Slack Workflow Builder webhook URL as a repository secret.'
    );
  }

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

  const response = await fetch(webhookUrl, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      title: pr.title,
      url: pr.html_url,
      author: pr.user.login,
      draft: pr.draft ? 'yes' : 'no',
      labeled_by: context.payload.sender.login,
    }),
  });
  if (!response.ok) {
    throw new Error(
      `Slack webhook responded ${response.status}: ${await response.text()}`
    );
  }

  if (fromReviewRequest) {
    // GITHUB_TOKEN events don't start workflows, so this doesn't post it again
    await github.rest.issues.addLabels({...params, labels: [REVIEW_LABEL]});
  }

  core.info(`Asked design engineering to review ${pr.html_url}.`);
}
