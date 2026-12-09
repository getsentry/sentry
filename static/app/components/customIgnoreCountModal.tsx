import {lazy} from 'react';

import type {CustomIgnoreCountModalProps} from './customIgnoreCountModalContent';
import {LazyLoad} from './lazyLoad';

// The body pulls in the legacy form fields, which nothing else on the pages
// that offer archiving needs.
const LazyCustomIgnoreCountModalContent = lazy(() =>
  import('./customIgnoreCountModalContent').then(m => ({
    default: m.CustomIgnoreCountModalContent,
  }))
);

export function CustomIgnoreCountModal(props: CustomIgnoreCountModalProps) {
  return <LazyLoad LazyComponent={LazyCustomIgnoreCountModalContent} {...props} />;
}
