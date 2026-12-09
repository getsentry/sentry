import {IconWarning} from '@sentry/icons/warning';

import {Flex} from '@sentry/scraps/layout';
import {Text, type TextProps} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';

interface SampledDataStatusProps {
  isLoadingFullAccuracy: boolean;
  isSampled: boolean;
  size?: TextProps<'span'>['size'];
}

export function SampledDataStatus({
  isLoadingFullAccuracy,
  isSampled,
  size,
}: SampledDataStatusProps) {
  if (isLoadingFullAccuracy) {
    return (
      <Flex align="center" gap="sm">
        <LoadingIndicator size={16} style={{margin: 0}} />
        <Text size={size} variant="muted">
          {t('Showing sampled data, loading full data...')}
        </Text>
      </Flex>
    );
  }

  if (isSampled) {
    return (
      <Flex align="center" gap="sm">
        <IconWarning variant="muted" size="xs" />
        <Text size={size} variant="muted">
          {t('Showing sampled data, which may differ from what the monitor evaluates')}
        </Text>
      </Flex>
    );
  }

  return null;
}
