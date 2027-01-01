import {Fragment} from 'react';
import {keyframes} from '@emotion/react';
import styled from '@emotion/styled';
import {IconRefresh} from '@sentry/icons/refresh';

import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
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
import {canManageIntegrations, getIntegrationStatus} from 'sentry/utils/integrationUtil';

import {getIntegrationProblem} from './getIntegrationProblem';
import type {HealthCheckStatus, IntegrationHealth} from './useIntegrationHealth';

const SENTRY_IP_ADDRESSES_URL =
  'https://docs.sentry.io/security-legal-pii/security/ip-ranges/#outbound-requests';

interface Props {
  checkStatus: HealthCheckStatus | undefined;
  health: IntegrationHealth | undefined;
  integration: OrganizationIntegration;
  onCheckAgain: () => void;
  onInstall: (integration: Integration) => void;
  onReconnectStart: () => void;
  onReconnected: () => void;
  organization: Organization;
  provider: IntegrationProvider;
}

/**
 * Says why Sentry can't access an integration and how to fix it, and follows a new check from
 * start to finish.
 */
export function IntegrationHealthAlert(props: Props) {
  const {checkStatus, health, integration} = props;
  const hasAlert =
    getIntegrationStatus(integration) === 'active' && (checkStatus || health?.reason);

  // Stays the same element from one alert to the next, so screen readers announce the change.
  return hasAlert ? (
    <Container role="status">
      <HealthAlert {...props} />
    </Container>
  ) : null;
}

function HealthAlert({
  checkStatus,
  health,
  integration,
  onCheckAgain,
  onInstall,
  onReconnectStart,
  onReconnected,
  organization,
  provider,
}: Props) {
  if (checkStatus === 'checking') {
    return (
      <Alert variant="info" icon={<SpinningIconRefresh aria-hidden />}>
        <Text as="div" bold>
          {t('Checking %s…', integration.name)}
        </Text>
        {t('This can take a few minutes. You can leave this page.')}
      </Alert>
    );
  }

  if (checkStatus === 'done' && !health?.reason) {
    return (
      <Alert variant="success">
        <Text as="div" bold>
          {t('%s is working again', integration.name)}
        </Text>
        {t('Sentry can access it, and is updating its repositories.')}
      </Alert>
    );
  }

  if (!health?.reason) {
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
        {canFix && problem.showUninstallWarning && (
          <Text as="div">
            {t(
              "Uninstalling also deletes its code mappings and their code owners, so you'll have to set those up again."
            )}
          </Text>
        )}
        {canFix && (
          <Flex gap="md" wrap="wrap">
            <FixButton
              fix={problem.fix}
              integration={integration}
              onInstall={installed => {
                if (installed.id === integration.id) {
                  onReconnected();
                  return;
                }
                toast.success(
                  t(
                    '%s was added as a new installation. Uninstall %s if you no longer need it. That also deletes its code mappings and their code owners.',
                    installed.name,
                    integration.name
                  )
                );
                onInstall(installed);
              }}
              onStart={onReconnectStart}
              organization={organization}
              provider={provider}
            />
            <Button size="xs" icon={<IconRefresh />} onClick={onCheckAgain}>
              {t('Check again')}
            </Button>
          </Flex>
        )}
        <HealthTimes health={health} isStillBroken={checkStatus === 'done'} />
      </Stack>
    </Alert>
  );
}

function FixButton({
  fix,
  integration,
  onInstall,
  onStart,
  organization,
  provider,
}: {
  fix: ReturnType<typeof getIntegrationProblem>['fix'];
  integration: OrganizationIntegration;
  onInstall: (integration: Integration) => void;
  onStart: () => void;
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
          onClick={() => {
            onStart();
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
            });
          }}
        >
          {fix.label}
        </Button>
      );
    default:
      return null;
  }
}

function HealthTimes({
  health,
  isStillBroken,
}: {
  health: IntegrationHealth;
  isStillBroken: boolean;
}) {
  const {firstFailedAt, lastFailedAt} = health;
  if (!firstFailedAt || !lastFailedAt) {
    return null;
  }
  const times = {
    date: <DateTime date={firstFailedAt} mode="date" />,
    duration: <TimeSince date={firstFailedAt} suffix="" />,
    lastChecked: <TimeSince date={lastFailedAt} />,
  };
  return (
    <Text size="sm" variant="muted">
      {isStillBroken
        ? tct(
            'Still not working, since [date] ([duration]) · Last checked [lastChecked]',
            times
          )
        : tct(
            'Not working since [date] ([duration]) · Last checked [lastChecked]',
            times
          )}
    </Text>
  );
}

const spin = keyframes`
  to {
    transform: rotate(360deg);
  }
`;

const SpinningIconRefresh = styled(IconRefresh)`
  animation: ${spin} 1s linear infinite;
`;
