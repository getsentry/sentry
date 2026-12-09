import {lazy} from 'react';

import {LazyLoad} from 'sentry/components/lazyLoad';

import type {ShareIssueModalProps} from './shareModalContent';

const LazyShareIssueModalContent = lazy(() =>
  import('./shareModalContent').then(m => ({default: m.ShareIssueModalContent}))
);

export function ShareIssueModal(props: ShareIssueModalProps) {
  return <LazyLoad LazyComponent={LazyShareIssueModalContent} {...props} />;
}
