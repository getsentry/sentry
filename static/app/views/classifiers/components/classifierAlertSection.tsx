import {useId} from 'react';

import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {ToggleCard} from '@sentry/scraps/toggleCard';

import {t} from 'sentry/locale';

interface ClassifierAlertSectionProps {
  children: React.ReactNode;
  hasMonitor: boolean;
  onHasMonitorChange: (hasMonitor: boolean) => void;
}

export function ClassifierAlertSection({
  children,
  hasMonitor,
  onHasMonitorChange,
}: ClassifierAlertSectionProps) {
  const name = useId();

  return (
    <Stack gap="md" role="radiogroup" aria-label={t('Alert frequency')}>
      <Stack gap="xs">
        <Text>{t('Alert frequency')}</Text>
        <Text size="sm" variant="muted">
          {t('Get notified when this classifier has too many matches.')}
        </Text>
      </Stack>
      <ToggleCard
        variant="radio"
        name={name}
        value="threshold"
        padding="lg"
        aria-label={t('Custom threshold')}
        checked={hasMonitor}
        onChange={() => onHasMonitorChange(true)}
        details={children}
      >
        <Flex gap="md" align="center">
          <ToggleCard.Indicator />
          <Text bold size="sm">
            {t('Custom threshold')}
          </Text>
        </Flex>
      </ToggleCard>
      <ToggleCard
        variant="radio"
        name={name}
        value="later"
        padding="lg"
        aria-label={t("I'll set up alerts later")}
        checked={!hasMonitor}
        onChange={() => onHasMonitorChange(false)}
      >
        <Flex gap="md">
          <ToggleCard.Indicator />
          <Stack gap="xs">
            <Text bold size="sm">
              {t("I'll set up alerts later")}
            </Text>
            <Text variant="secondary" size="sm">
              {t('You can do this on the classifier page at any time')}
            </Text>
          </Stack>
        </Flex>
      </ToggleCard>
    </Stack>
  );
}
