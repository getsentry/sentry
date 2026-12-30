import {Fragment} from 'react';

import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {TimeSince} from 'sentry/components/timeSince';
import {t, tct} from 'sentry/locale';
import type {
  Integration,
  IntegrationProvider,
  OrganizationIntegration,
} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';
import {useAddIntegration} from 'sentry/utils/integrations/useAddIntegration';
import {canManageIntegrations} from 'sentry/utils/integrationUtil';

import {getIntegrationProblem} from './getIntegrationProblem';
import {isIntegrationBroken, type IntegrationHealth} from './useIntegrationHealth';

const SENTRY_IP_ADDRESSES_URL =
  'https://docs.sentry.io/security-legal-pii/security/ip-ranges/#outbound-requests';

interface Props {
  health: IntegrationHealth | undefined;
  integration: OrganizationIntegration;
  onInstall: (integration: Integration) => void;
  organization: Organization;
  provider: IntegrationProvider;
}

/**
 * Says why Sentry can't access an integration and how to fix it.
 */
export function IntegrationHealthAlert({
  health,
  integration,
  onInstall,
  organization,
  provider,
}: Props) {
  if (!health?.reason || !isIntegrationBroken(integration, health)) {
    return null;
  }

  const problem = getIntegrationProblem(health.reason, integration, provider);
  const canFix = canManageIntegrations(organization);

  return (
    <Alert variant="danger">
      <Stack gap="md">
        <div>
          <Text as="div" bold>
            {problem.title}
          </Text>
          {problem.cause}{' '}
          {canFix
            ? problem.solution
            : t('Ask an organization owner, manager, or admin in Sentry to fix this.')}
          {canFix && problem.showIpAddresses && (
            <Fragment>
              {' '}
              <Text wrap="nowrap">
                <ExternalLink href={SENTRY_IP_ADDRESSES_URL}>
                  {t("See Sentry's IP addresses")}
                </ExternalLink>
              </Text>
            </Fragment>
          )}
        </div>
        {canFix && problem.fix && (
          <Flex gap="md" wrap="wrap">
            <FixButton
              fix={problem.fix}
              integration={integration}
              onInstall={installed => {
                if (installed.id === integration.id) {
                  toast.success(
                    t(
                      '%s was reconnected. Reload this page in a few minutes to see if it works.',
                      installed.name
                    )
                  );
                  return;
                }
                toast.success(
                  t(
                    '%s was added as a new installation. Uninstall %s if you no longer need it.',
                    installed.name,
                    integration.name
                  )
                );
                onInstall(installed);
              }}
              organization={organization}
              provider={provider}
            />
          </Flex>
        )}
        <HealthTimes health={health} />
      </Stack>
    </Alert>
  );
}

function FixButton({
  fix,
  integration,
  onInstall,
  organization,
  provider,
}: {
  fix: ReturnType<typeof getIntegrationProblem>['fix'];
  integration: OrganizationIntegration;
  onInstall: (integration: Integration) => void;
  organization: Organization;
  provider: IntegrationProvider;
}) {
  const {startFlow} = useAddIntegration();

  switch (fix?.type) {
    case 'external':
      return (
        <LinkButton size="xs" variant="primary" href={fix.url} external>
          {fix.label}
        </LinkButton>
      );
    case 'configure':
      return (
        <LinkButton
          size="xs"
          variant="primary"
          to={`/settings/${organization.slug}/integrations/${provider.key}/${integration.id}/`}
        >
          {fix.label}
        </LinkButton>
      );
    case 'install':
      return (
        <Button
          size="xs"
          variant="primary"
          onClick={() =>
            startFlow({
              provider,
              organization,
              onInstall,
              // The default toast says the integration was "added".
              suppressSuccessMessage: true,
              analyticsParams: {
                view: 'integrations_directory_integration_detail',
                already_installed: true,
              },
            })
          }
        >
          {fix.label}
        </Button>
      );
    default:
      return null;
  }
}

function HealthTimes({health}: {health: IntegrationHealth}) {
  const {firstFailedAt, lastFailedAt} = health;
  if (!firstFailedAt || !lastFailedAt) {
    return null;
  }
  return (
    <Text size="sm" variant="muted">
      {tct('Not working since [date] ([duration]) · Last checked [lastChecked]', {
        date: <DateTime date={firstFailedAt} mode="date" />,
        duration: <TimeSince date={firstFailedAt} suffix="" />,
        lastChecked: <TimeSince date={lastFailedAt} />,
      })}
    </Text>
  );
}
