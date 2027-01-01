import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Text} from '@sentry/scraps/text';

import {t, tn} from 'sentry/locale';
import type {Integration, IntegrationProvider} from 'sentry/types/integrations';
import {oxfordizeArray} from 'sentry/utils/oxfordizeArray';

/** Naming more than this many would make the alert hard to read. */
const MAX_NAMES = 3;

interface Props {
  brokenIntegrations: Integration[];
  onSelectConfigurations: () => void;
  provider: IntegrationProvider;
  totalCount: number;
}

/**
 * Says how many of a provider's installations Sentry can't access, and points to the tab that
 * explains why.
 */
export function IntegrationHealthSummary({
  brokenIntegrations,
  onSelectConfigurations,
  provider,
  totalCount,
}: Props) {
  const brokenCount = brokenIntegrations.length;
  if (brokenCount === 0) {
    return null;
  }

  return (
    <Alert.Container>
      <Alert
        variant="danger"
        trailingItems={
          <Button size="xs" variant="primary" onClick={onSelectConfigurations}>
            {t('See what to fix')}
          </Button>
        }
      >
        <Text as="div" bold>
          {totalCount === 1
            ? t("Your %s installation isn't working", provider.name)
            : tn(
                "%s of your %s %s installations isn't working",
                "%s of your %s %s installations aren't working",
                brokenCount,
                totalCount,
                provider.name
              )}
        </Text>
        {brokenCount > MAX_NAMES
          ? t(
              "Sentry can't access them. Until that's fixed, features like suspect commits and stack trace links may not work."
            )
          : t(
              "Sentry can't access %s. Until that's fixed, features like suspect commits and stack trace links may not work.",
              oxfordizeArray(brokenIntegrations.map(({name}) => name))
            )}
      </Alert>
    </Alert.Container>
  );
}
