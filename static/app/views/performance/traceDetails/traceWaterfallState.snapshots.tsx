import {Container} from '@sentry/scraps/layout';

import {RequestError} from 'sentry/utils/requestError/requestError';

import type {TraceQueryResult} from './traceApi/useTrace';
import {TraceWaterfallState} from './traceWaterfallState';

function createFailedTrace(): TraceQueryResult {
  const error = new RequestError('GET', '/trace/', new Error('Failed to load trace'));
  error.status = 500;
  const trace: Partial<TraceQueryResult> = {failureCount: 1, error};
  return trace as TraceQueryResult;
}

describe('TraceWaterfallState', () => {
  it.snapshot.each([360, 1200])(
    'error in a %spx container',
    width => (
      <Container position="relative" width={`${width}px`} height="400px">
        <TraceWaterfallState.Error trace={createFailedTrace()} />
      </Container>
    ),
    width => ({viewport: width + 16})
  );
});
