import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {BreadcrumbTitle} from 'sentry/views/settings/components/settingsBreadcrumb/breadcrumbTitle';

import {SubscriptionPageContainer} from 'getsentry/views/subscriptionPage/components/subscriptionPageContainer';

/**
 * Redesigned subscription overview page, gated behind the
 * `subscription-page-redesign` feature flag. Its sections are still to come.
 */
export function SubscriptionOverview() {
  const organization = useOrganization();

  return (
    <SubscriptionPageContainer padding="2xl 3xl">
      <SentryDocumentTitle
        title={t('Billing & Subscription')}
        orgSlug={organization.slug}
      />
      <BreadcrumbTitle title={t('Overview')} />
      <Flex justify="center">
        <Stack gap="xs" width="100%" maxWidth="1000px">
          <Heading as="h1" size="xl">
            {t('Billing & Subscription')}
          </Heading>
          <Text variant="muted">
            {t('Manage your plan, usage, and payment settings')}
          </Text>
        </Stack>
      </Flex>
    </SubscriptionPageContainer>
  );
}
