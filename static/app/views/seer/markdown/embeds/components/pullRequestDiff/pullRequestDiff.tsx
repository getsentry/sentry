import {lazy} from 'react';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {resourceLinkMarkdown} from 'sentry/views/seer/markdown/embeds/components/resourceLink';
import {defineSeerEmbed} from 'sentry/views/seer/markdown/embeds/utils';

import {getPullRequestTitle} from './pullRequestTitle';

const LazyPullRequestDiffBlock = lazy(async () => {
  const {PullRequestDiffBlock} = await import('./pullRequestDiffBlock');
  return {default: PullRequestDiffBlock};
});

export const PullRequestDiff = defineSeerEmbed({
  name: 'pullRequestDiff',
  render(props, level) {
    if (level === 'markdown') {
      const title = getPullRequestTitle(props);
      return (props.url && resourceLinkMarkdown(props.url, title)) || title;
    }
    return <LazyLoad LazyComponent={LazyPullRequestDiffBlock} {...props} />;
  },
});
