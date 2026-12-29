import {useCallback, useMemo, useState} from 'react';
import styled from '@emotion/styled';
import {IconAdd} from '@sentry/icons/add';
import {IconChevron} from '@sentry/icons/chevron';
import {IconOpen} from '@sentry/icons/open';
import {IconSeer} from '@sentry/icons/seer';

import {Button, ButtonBar, LinkButton, type ButtonBarProps} from '@sentry/scraps/button';
import {MenuComponents} from '@sentry/scraps/compactSelect';
import {DropdownMenu, type MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {Flex} from '@sentry/scraps/layout';
import {Footer} from '@sentry/scraps/menu';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Tooltip} from '@sentry/scraps/tooltip';

import type {CodingAgentIntegration} from 'sentry/components/events/autofix/useAutofix';
import {useAutofixCreatePrGate} from 'sentry/components/events/autofix/useAutofixCreatePrGate';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PluginIcon} from 'sentry/icons/pluginIcon';
import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useCodingAgents} from 'sentry/views/seer/autofix/useCodingAgents';

import {useOpenSeerLink} from './openSeerButton';
import {
  type ActionableSectionKey,
  isSingleRunAtRootCause,
  useNextAction,
} from './overviewActions';
import type {OverviewRun, ProjectConfig} from './types';

export function OverviewCardAction({
  run,
  sectionKey,
  projectConfig,
}: {
  run: OverviewRun;
  sectionKey: ActionableSectionKey;
  projectConfig?: ProjectConfig;
}) {
  const organization = useOrganization();
  // Defer agent-option fetches until the dropdown opens to avoid per-card repo pagination.
  const [menuOpened, setMenuOpened] = useState(false);

  const {autofix, config, isDispatched, trigger, verifyRunCanContinue} = useNextAction({
    run,
    sectionKey,
  });
  const {to: openSeerTo, trackOpen} = useOpenSeerLink(run, sectionKey);
  const singleRunAtRootCause = isSingleRunAtRootCause(run, sectionKey);

  const repoEligibility = projectConfig
    ? {
        hasReposConnected: projectConfig.hasReposConnected,
        hasNonGithubRepo: projectConfig.hasNonGithubRepo ?? false,
      }
    : undefined;

  const {
    codingAgentIntegrations,
    codingAgentDisabledReason,
    handleCodingAgentHandoff,
    isLoading: isLoadingOptions,
  } = useCodingAgents({
    autofix,
    group: {id: run.groupId, project: run.issue.project},
    runId: run.seerRunId,
    step: config.handoffStep,
    referrer: 'autofix-overview',
    enabled: menuOpened,
    repoEligibility,
  });
  const handleVerifiedCodingAgentHandoff = useCallback(
    async (integration: CodingAgentIntegration) => {
      if (await verifyRunCanContinue()) {
        handleCodingAgentHandoff(integration);
      }
    },
    [handleCodingAgentHandoff, verifyRunCanContinue]
  );

  const isDraftPr = sectionKey === 'code_changes_ready';
  const {
    permissionsTarget,
    readOnlyReason,
    isPending: isCreatePrGatePending,
  } = useAutofixCreatePrGate({group: {id: run.groupId}, enabled: isDraftPr});

  const menuItems = useMemo<MenuItemProps[]>(() => {
    if (isLoadingOptions) {
      return [
        {
          key: 'loading',
          textValue: t('Loading'),
          disabled: true,
          label: (
            <Flex justify="center" padding="sm">
              <LoadingIndicator mini size={20} />
            </Flex>
          ),
        },
      ];
    }

    const agentItems = (codingAgentIntegrations ?? []).map(integration => {
      const actionLabel =
        integration.requires_identity && !integration.has_identity
          ? t('Setup %s', integration.name)
          : t('Send to %s', integration.name);
      return {
        key: `agent:${integration.id ?? integration.provider}`,
        textValue: actionLabel,
        label: (
          <Flex gap="md" align="center">
            <PluginIcon pluginId={integration.provider} size={16} />
            <span>{actionLabel}</span>
          </Flex>
        ),
        disabled: defined(codingAgentDisabledReason),
        tooltip: codingAgentDisabledReason,
        onAction: () => handleVerifiedCodingAgentHandoff(integration),
      };
    });

    return [
      {
        key: 'open-seer',
        textValue: t('Open Seer'),
        label: (
          <Flex gap="md" align="center">
            <IconSeer size="sm" />
            <span>{t('Open Seer')}</span>
          </Flex>
        ),
        to: openSeerTo,
        onAction: trackOpen,
      },
      ...agentItems,
    ];
  }, [
    isLoadingOptions,
    codingAgentIntegrations,
    codingAgentDisabledReason,
    handleVerifiedCodingAgentHandoff,
    openSeerTo,
    trackOpen,
  ]);

  if (isDispatched) {
    return (
      <ActionButtonBar>
        <Button size="sm" variant="secondary" disabled icon={<ButtonSpinner size={14} />}>
          {config.busyLabel}
        </Button>
      </ActionButtonBar>
    );
  }

  const permissionsButton = permissionsTarget ? (
    <Tooltip
      title={t(
        'You need to grant write permissions for your %s integration',
        permissionsTarget.integration.provider.name
      )}
      skipWrapper
    >
      <LinkButton
        size="sm"
        variant="secondary"
        icon={<IconOpen />}
        href={permissionsTarget.url}
        external
      >
        {t('Update permissions')}
      </LinkButton>
    </Tooltip>
  ) : null;

  return (
    <ActionButtonBar>
      {permissionsButton ??
        (singleRunAtRootCause ? (
          <LinkButton
            size="sm"
            variant="secondary"
            icon={<IconSeer />}
            to={openSeerTo}
            onClick={trackOpen}
          >
            {t('Open Autofix')}
          </LinkButton>
        ) : (
          <Button
            size="sm"
            variant="secondary"
            icon={<config.Icon />}
            onClick={trigger}
            disabled={isCreatePrGatePending || defined(readOnlyReason)}
            tooltipProps={{title: readOnlyReason ?? config.description}}
          >
            {config.label}
          </Button>
        ))}
      <DropdownMenu
        items={menuItems}
        trigger={(triggerProps, isOpen) => (
          <OverlayTrigger.IconButton
            {...triggerProps}
            size="sm"
            variant="secondary"
            icon={<IconChevron direction={isOpen ? 'up' : 'down'} size="xs" />}
            aria-label={t('More Seer options')}
          />
        )}
        position="bottom-end"
        shouldCloseOnBlur={false}
        onOpenChange={isOpen => isOpen && setMenuOpened(true)}
        menuFooter={
          <Footer>
            <MenuComponents.CTALinkButton
              icon={<IconAdd />}
              to={`/settings/${organization.slug}/integrations/?category=coding%20agent`}
            >
              {t('Add Integration')}
            </MenuComponents.CTALinkButton>
          </Footer>
        }
      />
    </ActionButtonBar>
  );
}

export const ButtonSpinner = styled(LoadingIndicator)`
  margin: 0;
`;

export function ActionButtonBar(props: ButtonBarProps) {
  return (
    <ButtonBar
      width={{zero: '100%', sm: 'auto'}}
      columns={{zero: 'minmax(0, 1fr)', sm: 'auto'}}
      {...props}
    />
  );
}
