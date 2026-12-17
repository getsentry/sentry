import {EmbedStory, EmbedVariant} from './embedStory';

/**
 * No endpoint lists an organization's pull requests, so this shows a fixed public
 * one. An organization not connected to getsentry/sentry sees the error state.
 */
export function PullRequestDiffEmbedStory() {
  return (
    <EmbedStory name="pullRequestDiff">
      <EmbedVariant
        name="pullRequestDiff"
        label="Pull request"
        data={{
          repo: 'getsentry/sentry',
          number: 134581,
          url: 'https://github.com/getsentry/sentry/pull/134581',
        }}
      />
    </EmbedStory>
  );
}
