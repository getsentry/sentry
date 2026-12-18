import {Container} from '@sentry/scraps/layout';
import {StatusIndicator} from '@sentry/scraps/statusIndicator';

import {getSeverityColorVariant} from './utils';

interface SeverityValueIndicatorProps {
  value: string;
}

export function SeverityValueIndicator({value}: SeverityValueIndicatorProps) {
  return (
    <Container alignSelf="center">
      {props => (
        <StatusIndicator
          {...props}
          animationIterationCount={0}
          data-test-id="severity-indicator"
          variant={getSeverityColorVariant(value)}
        />
      )}
    </Container>
  );
}
