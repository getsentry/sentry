import type {EmbedOutput} from 'sentry/views/seer/markdown/embeds/utils';

export function getPullRequestTitle({
  repo,
  number,
}: Pick<EmbedOutput<'pullRequestDiff'>, 'number' | 'repo'>): string {
  return `${repo}#${number}`;
}
