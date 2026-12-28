import {Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import type {SessionHealthDetector} from 'sentry/types/workflowEngine/detectors';
import {describeSessionHealthDetector} from 'sentry/views/detectors/components/forms/sessionHealth/sessionHealthFormData';

export function SessionHealthMonitor({detector}: {detector: SessionHealthDetector}) {
  return (
    <Stack gap="sm">
      <Heading as="h4" size="xs">
        {t('Rules')}
      </Heading>
      <Text>{describeSessionHealthDetector(detector)}</Text>
    </Stack>
  );
}
