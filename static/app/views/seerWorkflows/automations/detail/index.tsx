import {Fragment, useRef, useState} from 'react';
import {Outlet, useLocation, useNavigate} from 'react-router';
import {useTheme} from '@emotion/react';
import {IconDelete} from '@sentry/icons/delete';
import {IconEdit} from '@sentry/icons/edit';
import {IconPause} from '@sentry/icons/pause';
import {IconPlay} from '@sentry/icons/play';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {LinkTabs} from '@sentry/scraps/tabs';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {EditableText} from 'sentry/components/editableText';
import {NotFound} from 'sentry/components/errors/notFound';
import {UserBadge} from 'sentry/components/idBadge/userBadge';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tct, tn} from 'sentry/locale';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useUserFromId} from 'sentry/utils/useUserFromId';
import {TopBar} from 'sentry/views/navigation/topBar';
import {useTopOffset} from 'sentry/views/navigation/useTopOffset';
import {NotFoundPage} from 'sentry/views/notFoundPage';
import type {AutomationConfig} from 'sentry/views/seerWorkflows/automations';
import type {AutomationFormHandle} from 'sentry/views/seerWorkflows/automations/baseForm';
import {
  useDeleteConfig,
  useFetchConfigs,
  useIsUpdatingConfig,
  useManualRun,
  useUpdateConfig,
} from 'sentry/views/seerWorkflows/automations/hooks/configs';
import {STRATEGY_META} from 'sentry/views/seerWorkflows/strategies';
import type {WorkflowStrategy} from 'sentry/views/seerWorkflows/types';
import {
  AUTO_REFRESH_INTERVAL,
  getAutomationDetailPath,
  getAutomationsPath,
  useAutomationsEnabled,
} from 'sentry/views/seerWorkflows/utils';

import type {AutomationDetailOutletContext} from './configuration';

export default function AutomationDetail() {
  const theme = useTheme();
  const {pageContentTop} = useTopOffset();
  const organization = useOrganization();
  const location = useLocation();
  const activeTab: 'configuration' | 'runs' = location.pathname.endsWith('/runs/')
    ? 'runs'
    : 'configuration';

  const automationsEnabled = useAutomationsEnabled();
  const {automationId} = useParams<{automationId: string}>();
  const basePath = getAutomationDetailPath(organization.slug, automationId);
  const navigate = useNavigate();

  const {data, isPending, isError, refetch} = useFetchConfigs(
    {ids: [automationId]},
    {refetchInterval: AUTO_REFRESH_INTERVAL}
  );
  const config: AutomationConfig | undefined = data?.json.configs[0];
  const strategy = config?.strategy ?? '';
  const strategyMeta = Object.hasOwn(STRATEGY_META, strategy)
    ? STRATEGY_META[strategy as WorkflowStrategy]
    : undefined;
  const title = config?.name ?? strategyMeta?.label ?? strategy;
  const updateConfig = useUpdateConfig({configId: automationId});
  const deleteConfig = useDeleteConfig({configId: automationId});
  const isUpdatingConfig = useIsUpdatingConfig({configId: automationId});
  const manualRun = useManualRun({configId: automationId});
  const [isConfiguring, setIsConfiguring] = useState(false);
  const [draftName, setDraftName] = useState('');
  const [formHasChanges, setFormHasChanges] = useState(false);
  const [monitorsPending, setMonitorsPending] = useState(false);
  const formRef = useRef<AutomationFormHandle>(null);
  const formId = `automation-config-${automationId}`;
  // Leaving the configuration tab unmounts the form, discarding any unsaved changes
  const [prevActiveTab, setPrevActiveTab] = useState(activeTab);
  if (activeTab !== prevActiveTab) {
    setPrevActiveTab(activeTab);
    if (prevActiveTab === 'configuration') {
      setIsConfiguring(false);
    }
  }
  // Start each tab at the top. Reset every ancestor's scroll on tab change.
  const pageRef = useRef<HTMLDivElement>(null);
  const scrollToTop = () => {
    for (let node = pageRef.current?.parentElement; node; node = node.parentElement) {
      node.scrollTop = 0;
    }
  };

  if (!automationsEnabled) {
    return <NotFound />;
  }

  if (!config) {
    return (
      <Container padding="xl">
        {isPending ? (
          <Fragment>
            <TopBar.Slot
              name="breadcrumbs"
              title={{type: 'page-title', label: t('Automations')}}
            />
            <LoadingIndicator />
          </Fragment>
        ) : isError ? (
          <LoadingError onRetry={refetch} />
        ) : (
          <NotFoundPage
            title={t('Unknown Automation')}
            parent={t('Automations')}
            returnTo={{
              label: t('Go to automations'),
              to: getAutomationsPath(organization.slug),
            }}
          />
        )}
      </Container>
    );
  }

  // A new automation's updated time matches its created time, to the second
  const wasUpdated =
    Math.floor(new Date(config.dateUpdated).getTime() / 1000) !==
    Math.floor(new Date(config.dateAdded).getTime() / 1000);

  const headerDetails = (
    <Stack direction="row" align="center" gap="md" wrap="wrap">
      <Text size="sm" variant="muted">
        {config.dateLastRun === undefined
          ? t('No runs yet')
          : tct('Last run [time]', {
              time: <TimeSince date={config.dateLastRun} tooltipPrefix={t('Last run')} />,
            })}
      </Text>
      <Stack.Separator />
      {config.nextFireAt && (
        <Fragment>
          <Text size="sm" variant="muted">
            {tct('Next run [time]', {
              time: <TimeSince date={config.nextFireAt} tooltipPrefix={t('Next run')} />,
            })}
          </Text>
          <Stack.Separator />
        </Fragment>
      )}
      <Text size="sm" variant="muted">
        {config.strategy === 'breached_metric_investigation'
          ? tn('%s monitor connected', '%s monitors connected', config.monitorIds.length)
          : config.projects.includes(ALL_ACCESS_PROJECTS)
            ? t('All projects')
            : tn('%s project', '%s projects', config.projects.length)}
      </Text>
      <Stack.Separator />
      <UpdateTimestamp kind="created" userId={config.createdBy} date={config.dateAdded} />
      {wasUpdated && (
        <Fragment>
          <Stack.Separator />
          <UpdateTimestamp
            kind="updated"
            userId={config.updatedBy}
            date={config.dateUpdated}
          />
        </Fragment>
      )}
    </Stack>
  );

  const actionButtons = isConfiguring ? (
    <Flex gap="sm">
      <Button
        size="sm"
        onClick={() => {
          formRef.current?.reset();
          setIsConfiguring(false);
        }}
      >
        {t('Cancel')}
      </Button>
      <Button
        size="sm"
        variant="primary"
        type="submit"
        form={formId}
        busy={isUpdatingConfig}
        disabled={monitorsPending || (!formHasChanges && draftName === title)}
      >
        {t('Save')}
      </Button>
    </Flex>
  ) : (
    <Flex gap="sm">
      <Button
        size="sm"
        icon={<IconDelete />}
        aria-label={t('Delete')}
        tooltipProps={{title: t('Delete')}}
        onClick={() =>
          openConfirmModal({
            message: t('Are you sure you want to delete this automation?'),
            confirmText: t('Delete'),
            priority: 'danger',
            onConfirm: () =>
              deleteConfig.mutate(undefined, {
                onSuccess: () => {
                  toast.success(t('Automation deleted.'));
                  navigate(getAutomationsPath(organization.slug));
                },
                onError: () => toast.error(t('Unable to delete automation.')),
              }),
          })
        }
      />
      <Button
        size="sm"
        disabled={isUpdatingConfig}
        aria-label={config.enabled ? t('Disable') : t('Enable')}
        tooltipProps={{title: config.enabled ? t('Disable') : t('Enable')}}
        icon={
          updateConfig.isPending ? (
            <LoadingIndicator size={14} style={{margin: 0}} />
          ) : config.enabled ? (
            <IconPause />
          ) : (
            <IconPlay />
          )
        }
        onClick={() =>
          updateConfig.mutate(
            {enabled: !config.enabled},
            {onError: () => toast.error(t('Unable to update automation.'))}
          )
        }
      />
      {config.strategy === 'scheduled_investigation' && (
        <Button
          size="sm"
          busy={manualRun.isPending}
          onClick={() =>
            manualRun.mutate(undefined, {
              onSuccess: () => toast.success(t('Run started.')),
              onError: error =>
                toast.error(t('Unable to run. %s', getRequestErrorUserMessage(error))),
            })
          }
        >
          {t('Run now')}
        </Button>
      )}
      <Button
        size="sm"
        variant="primary"
        icon={<IconEdit />}
        disabled={isUpdatingConfig}
        onClick={() => {
          setDraftName(title);
          setIsConfiguring(true);
          // The form lives on the configuration tab
          if (activeTab !== 'configuration') {
            scrollToTop();
            navigate(basePath);
          }
        }}
      >
        {t('Edit')}
      </Button>
    </Flex>
  );

  // TODO: Placeholder costs until the API provides them
  const headerCosts = (
    <Flex gap="xl">
      <Stack align="end">
        <Text size="sm" variant="muted">
          {t('Cost 30D')}
        </Text>
        <Text size="lg">$mock</Text>
      </Stack>
      <Stack align="end">
        <Text size="sm" variant="muted">
          {t('Cost per Run')}
        </Text>
        <Text size="lg">$mock</Text>
      </Stack>
    </Flex>
  );

  return (
    <SentryDocumentTitle title={title} orgSlug={organization.slug}>
      <Stack ref={pageRef}>
        <TopBar.Slot
          name="breadcrumbs"
          title={{type: 'page-title', label: title}}
          items={[
            {
              type: 'link',
              label: t('Automations'),
              to: getAutomationsPath(organization.slug),
            },
          ]}
        />
        <Stack
          gap="lg"
          padding="xl xl 0 xl"
          background="primary"
          borderBottomColor="primary"
          position="sticky"
          top={pageContentTop}
          style={{zIndex: theme.zIndex.stickyHeader}}
        >
          <Flex justify="between" align="start" gap="xl">
            <Stack gap="xs">
              <Flex gap="md" align="center">
                {isConfiguring ? (
                  <Heading as="h1" size="xl">
                    <EditableText
                      variant="compact"
                      value={draftName}
                      onChange={setDraftName}
                      // Clearing the name reverts the edit
                      allowEmpty
                      maxLength={64}
                      aria-label={t('Automation Name')}
                    />
                  </Heading>
                ) : (
                  <Heading as="h1" size="xl">
                    {title}
                  </Heading>
                )}
                {config.enabled ? (
                  <Tag variant="success">{t('Active')}</Tag>
                ) : (
                  <Tag variant="warning">{t('Paused')}</Tag>
                )}
              </Flex>
              <Text>{strategyMeta?.description ?? t('No description')}</Text>
              {headerDetails}
            </Stack>
            <Stack gap="md" align="end">
              {actionButtons}
              {headerCosts}
            </Stack>
          </Flex>
          <LinkTabs
            aria-label={t('Automation details')}
            value={activeTab}
            size="sm"
            onChange={scrollToTop}
          >
            {({TabList}) => (
              <TabList>
                <TabList.Item
                  key="configuration"
                  to={basePath}
                  textValue={t('Configuration')}
                >
                  <Text bold={activeTab === 'configuration'} variant="inherit">
                    {t('Configuration')}
                  </Text>
                </TabList.Item>
                <TabList.Item key="runs" to={`${basePath}runs/`} textValue={t('Runs')}>
                  <Text bold={activeTab === 'runs'} variant="inherit">
                    {t('Runs')}
                  </Text>
                </TabList.Item>
              </TabList>
            )}
          </LinkTabs>
        </Stack>
        <Container padding="xl">
          <Outlet
            context={
              {
                config,
                formId,
                formRef,
                isConfiguring,
                name: draftName,
                setFormHasChanges,
                setMonitorsPending,
                onSaved: () => setIsConfiguring(false),
              } satisfies AutomationDetailOutletContext
            }
          />
        </Container>
      </Stack>
    </SentryDocumentTitle>
  );
}

/**
 * When the automation was created or last updated, and by whom if that user can be found.
 */
function UpdateTimestamp({
  kind,
  userId,
  date,
}: {
  date: string;
  kind: 'created' | 'updated';
  userId: string | undefined;
}) {
  // userId can be NaN for bot updates
  const id = Number(userId);
  const {data: user, isLoading} = useUserFromId({id: Number.isNaN(id) ? undefined : id});

  const hasUser = !!user || isLoading;
  const label =
    kind === 'created'
      ? hasUser
        ? t('Created by')
        : t('Created')
      : hasUser
        ? t('Last updated by')
        : t('Last updated');

  return (
    <Flex gap="xs" align="center">
      <Text size="sm" variant="muted">
        {label}
      </Text>
      {user && (
        <UserBadge
          user={user}
          hideName
          hideEmail
          avatarSize={16}
          avatarProps={{hasTooltip: true}}
        />
      )}
      <Text size="sm" variant="muted">
        <TimeSince
          date={date}
          tooltipPrefix={kind === 'created' ? t('Created') : t('Last updated')}
        />
      </Text>
    </Flex>
  );
}
