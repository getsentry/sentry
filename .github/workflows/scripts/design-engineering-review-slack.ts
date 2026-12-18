/**
 * Posts a PR to the design-engineering team's Slack channel, so the team can
 * be asked to review a draft or agent PR without requesting reviewers, which
 * would notify every CODEOWNERS team.
 *
 * The webhook is a Slack Workflow Builder trigger. Each key of the payload is
 * a variable of that workflow, so they must stay strings with these names.
 *
 * Invoked via actions/github-script from
 * `.github/workflows/design-engineering-review-slack.yml`.
 */

/**
 * The subset of the actions/github-script arguments we use, typed locally
 * because @actions/github isn't a repo dependency.
 */
export interface PostArgs {
  context: {
    payload: {
      pull_request: {
        draft: boolean;
        html_url: string;
        title: string;
        user: {login: string};
      };
      sender: {login: string};
    };
  };
  core: {info: (message: string) => void};
  webhookUrl: string | undefined;
  fetch?: typeof globalThis.fetch;
}

export async function postDesignEngineeringReview({
  context,
  core,
  webhookUrl,
  fetch = globalThis.fetch,
}: PostArgs): Promise<void> {
  if (!webhookUrl) {
    throw new Error(
      'DESIGN_ENG_REVIEW_SLACK_WEBHOOK is not set. Add the Slack Workflow Builder webhook URL as a repository secret.'
    );
  }

  const pr = context.payload.pull_request;
  const payload = {
    title: pr.title,
    url: pr.html_url,
    author: pr.user.login,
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
