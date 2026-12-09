import {lazy} from 'react';

export const LazyScreenshotModal = lazy(() =>
  import('./modal').then(module => ({default: module.ScreenshotModal}))
);
