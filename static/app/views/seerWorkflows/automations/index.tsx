import {Fragment} from 'react';
import styled from '@emotion/styled';
import {IconAllProjects} from '@sentry/icons/allProjects';
import {IconClock} from '@sentry/icons/clock';
import {IconFire} from '@sentry/icons/fire';
import {IconSearch} from '@sentry/icons/search';
import {IconSentry} from '@sentry/icons/sentry';
import {IconSiren} from '@sentry/icons/siren';
import {useDebouncedValue} from '@tanstack/react-pacer';
import {useQueries} from '@tanstack/react-query';
import {parseAsArrayOf, parseAsString, parseAsStringLiteral, useQueryStates} from 'nuqs';

import {UserAvatar} from '@sentry/scraps/avatar';
import {Tag} from '@sentry/scraps/badge';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {EmptyState} from '@sentry/scraps/emptyState';
import {InfoText} from '@sentry/scraps/info';
import {InputGroup} from '@sentry/scraps/input';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Pagination} from '@sentry/scraps/pagination';
import {Heading, Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {NotFound} from 'sentry/components/errors/notFound';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {ProjectPageFilter} from 'sentry/components/pageFilters/project/projectPageFilter';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {ProjectList} from 'sentry/components/projectList';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tct, tn} from 'sentry/locale';
import type {User} from 'sentry/types/user';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {defined} from 'sentry/utils/defined';
import {userDisplayName} from 'sentry/utils/formatters';
import {getPaginationProps} from 'sentry/utils/pagination';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {useUserFromId} from 'sentry/utils/useUserFromId';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';
import {getStrategyLabel, STRATEGY_META} from 'sentry/views/seerWorkflows/strategies';
import type {
  SeerWorkflowConfigResponse,
  WorkflowStrategy,
} from 'sentry/views/seerWorkflows/types';
import {
  AUTO_REFRESH_INTERVAL,
  getAutomationDetailPath,
  useAutomationsEnabled,
} from 'sentry/views/seerWorkflows/utils';

import {useFetchConfigPage, useFetchConfigs} from './hooks/configs';
import {useMonitorsById} from './hooks/useMonitorsById';

/**
 * The narrowest a card may get before the grid drops to fewer columns per row.
 */
const MIN_CARD_WIDTH = '280px';

/**
 * How many project avatars/slugs a card shows before collapsing the rest.
 */
const MAX_VISIBLE_PROJECTS = 3;

/**
 * The most bullets the monitor tooltip shows. Lists that reach it show one
 * fewer monitor and end with a "+N more" bullet.
 */
const MAX_TOOLTIP_MONITORS = 6;

// TODO: Missing fields from backend - to add to configs API
type AdditionalConfig = {
  /**
   * What triggers the automation, shown in place of its schedule
   */
  trigger?: string;
};

// TODO: can just be Response type once API updated
export type AutomationConfig = SeerWorkflowConfigResponse & AdditionalConfig;

const LAST_RUN_VALUES = ['any', 'day', 'week', 'month', 'never'] as const;

type LastRun = (typeof LAST_RUN_VALUES)[number];

function ranInPastDays(days: number) {
  return (dateLastRun: string | undefined) =>
    dateLastRun !== undefined &&
    Date.now() - new Date(dateLastRun).getTime() <= days * 24 * 60 * 60 * 1000;
}

const LAST_RUN_FILTERS: Record<
  LastRun,
  {label: string; matches: (dateLastRun: string | undefined) => boolean}
> = {
  any: {label: t('Any time'), matches: () => true},
  day: {label: t('Past 24 hours'), matches: ranInPastDays(1)},
  week: {label: t('Past 7 days'), matches: ranInPastDays(7)},
  month: {label: t('Past 30 days'), matches: ranInPastDays(30)},
  never: {label: t('Never'), matches: dateLastRun => dateLastRun === undefined},
};

const TYPE_VALUES = [
  'scheduled_investigation',
  'triggered_investigation',
  'breached_metric_investigation',
] as const satisfies WorkflowStrategy[];

const listParsers = {
  cursor: parseAsString,
  lastRun: parseAsStringLiteral(LAST_RUN_VALUES).withDefault('any'),
  query: parseAsString.withDefault(''),
  createdBy: parseAsArrayOf(parseAsString).withDefault([]),
  type: parseAsArrayOf(parseAsStringLiteral(TYPE_VALUES)).withDefault([]),
};

function getTitle(config: AutomationConfig) {
  return config.name ?? getStrategyLabel(config.strategy);
}

function useCreators(configs: AutomationConfig[]) {
  const organization = useOrganization();
  const ids = Array.from(new Set(configs.map(config => config.createdBy))).filter(
    defined
  );
  return useQueries({
    queries: ids.map(id => ({
      ...apiOptions.as<User>()('/organizations/$organizationIdOrSlug/users/$userId/', {
        path: {organizationIdOrSlug: organization.slug, userId: id},
        staleTime: Infinity,
      }),
      retry: false,
    })),
    combine: results => results.map(result => result.data).filter(defined),
  });
}

export default function AutomationsListPage() {
  return (
    <PageFiltersContainer
      defaultSelection={{projects: [ALL_ACCESS_PROJECTS]}}
      skipLoadLastUsed
      disablePersistence
    >
      <AutomationsList />
    </PageFiltersContainer>
  );
}

export function AutomationsList() {
  const automationsEnabled = useAutomationsEnabled();
  const {projects} = useProjects();
  const {selection} = usePageFilters();
  const [{createdBy, cursor, lastRun, query, type}, setListState] =
    useQueryStates(listParsers);
  const [debouncedQuery] = useDebouncedValue(query, {wait: 250});

  // An empty selection means "My Projects"
  const project = selection.projects.includes(ALL_ACCESS_PROJECTS)
    ? undefined
    : selection.projects.length > 0
      ? selection.projects
      : projects.filter(p => p.isMember).map(p => Number(p.id));

  const {data, isPending, isLoadingError, refetch} = useFetchConfigPage(
    {
      createdBy,
      cursor: cursor ?? undefined,
      project,
      query: debouncedQuery,
      strategy: type,
    },
    {refetchInterval: AUTO_REFRESH_INTERVAL}
  );
  // The creator options come from every automation, not only the ones on this page
  const {data: allConfigs, isPending: isAllPending} = useFetchConfigs();

  const configs = data?.json.configs ?? [];
  const creators = useCreators(allConfigs ?? []);
  const {data: monitorsById} = useMonitorsById(
    configs.flatMap(config => config.monitorIds),
    {refetchInterval: AUTO_REFRESH_INTERVAL}
  );

  if (!automationsEnabled) {
    return <NotFound />;
  }

  if (isPending || isAllPending) {
    return <LoadingIndicator />;
  }

  if (isLoadingError) {
    return <LoadingError onRetry={refetch} />;
  }

  if (allConfigs?.length === 0) {
    return <EmptyState title={t('No automations yet.')} />;
  }

  const visibleConfigs = configs.filter(config =>
    LAST_RUN_FILTERS[lastRun].matches(config.dateLastRun)
  );

  return (
    <Stack gap="lg">
      <Flex gap="md" wrap="wrap">
        <Container flex="1" minWidth="200px">
          <InputGroup>
            <InputGroup.LeadingItems disablePointerEvents>
              <IconSearch size="sm" />
            </InputGroup.LeadingItems>
            <InputGroup.Input
              type="search"
              aria-label={t('Search automations')}
              placeholder={t('Search automations')}
              value={query}
              onChange={event => setListState({query: event.target.value, cursor: null})}
            />
          </InputGroup>
        </Container>
        <ProjectPageFilter resetParamsOnChange={['cursor']} />
        <CompactSelect
          multiple
          clearable
          options={TYPE_VALUES.map(value => ({value, label: STRATEGY_META[value].label}))}
          value={type}
          onChange={selected =>
            setListState({type: selected.map(option => option.value), cursor: null})
          }
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps} prefix={t('Type')}>
              {type.length === 0 ? t('All') : triggerProps.children}
            </OverlayTrigger.Button>
          )}
        />
        <CompactSelect
          options={LAST_RUN_VALUES.map(value => ({
            value,
            label: LAST_RUN_FILTERS[value].label,
          }))}
          value={lastRun}
          onChange={selected => setListState({lastRun: selected.value, cursor: null})}
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps} prefix={t('Last run')} />
          )}
        />
        <CompactSelect
          multiple
          clearable
          search
          options={creators.map(user => ({
            value: user.id,
            label: userDisplayName(user, false),
            leadingItems: <UserAvatar user={user} size={16} />,
          }))}
          value={createdBy}
          onChange={selected =>
            setListState({createdBy: selected.map(option => option.value), cursor: null})
          }
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps} prefix={t('Created by')}>
              {createdBy.length === 0 ? t('Anyone') : triggerProps.children}
            </OverlayTrigger.Button>
          )}
        />
      </Flex>
      {visibleConfigs.length === 0 ? (
        <EmptyState title={t('No automations match.')} />
      ) : (
        <Grid
          as="ul"
          columns={`repeat(auto-fill, minmax(min(${MIN_CARD_WIDTH}, 100%), 1fr))`}
          gap="lg"
          margin="0"
          padding="0"
        >
          {visibleConfigs.map(config => (
            <AutomationCard key={config.id} config={config} monitorsById={monitorsById} />
          ))}
        </Grid>
      )}
      <Pagination
        {...getPaginationProps(data?.headers.Link)}
        onCursor={newCursor => setListState({cursor: newCursor ?? null})}
      />
    </Stack>
  );
}

function AutomationCard({
  config,
  monitorsById,
}: {
  config: AutomationConfig;
  monitorsById: Map<string, Detector> | undefined;
}) {
  const organization = useOrganization();
  const {projects} = useProjects();
  const {data: createdByUser} = useUserFromId({
    id: config.createdBy ? Number(config.createdBy) : undefined,
  });
  const strategyMeta = Object.hasOwn(STRATEGY_META, config.strategy)
    ? STRATEGY_META[config.strategy as WorkflowStrategy]
    : undefined;

  const {enabled} = config;
  const isMetricStrategy = config.strategy === 'breached_metric_investigation';
  const trigger = isMetricStrategy ? t('Triggered by metric monitors') : config.trigger;
  const title = getTitle(config);
  const description = strategyMeta?.description ?? t('No description');
  const projectSlugs = config.projects.includes(ALL_ACCESS_PROJECTS)
    ? ['all']
    : config.projects
        .map(id => projects.find(p => p.id === String(id))?.slug)
        .filter((slug): slug is string => slug !== undefined);

  return (
    <Container as="li" display="grid">
      <CardLink to={getAutomationDetailPath(organization.slug, config.id)}>
        <CardStack
          gap="lg"
          height="100%"
          minWidth="0"
          padding="xl"
          borderColor="primary"
          radius="md"
          background="primary"
        >
          <Stack gap="lg" flex="1">
            <Tooltip title={title} showOnlyOnOverflow skipWrapper>
              <Heading as="h3" size="md" ellipsis>
                {title}
              </Heading>
            </Tooltip>
            <Flex align="center" gap="sm">
              {enabled ? (
                trigger ? (
                  <Tag variant="muted" icon={<IconFire />}>
                    {trigger}
                  </Tag>
                ) : (
                  config.nextFireAt && (
                    <Tag variant="muted" icon={<IconClock />}>
                      {tct('Next run [time]', {
                        time: (
                          <TimeSince
                            date={config.nextFireAt}
                            tooltipPrefix={t('Next run')}
                          />
                        ),
                      })}
                    </Tag>
                  )
                )
              ) : (
                <Tag variant="warning">{t('Paused')}</Tag>
              )}
              {config.createdBy ? (
                createdByUser && (
                  <UserAvatar
                    user={createdByUser}
                    size={16}
                    hasTooltip
                    tooltip={t('Created by %s', userDisplayName(createdByUser))}
                  />
                )
              ) : (
                <Tooltip title={t('Built and maintained by Sentry')}>
                  <IconSentry size="xs" variant="muted" />
                </Tooltip>
              )}
            </Flex>
            {description && <Text as="p">{description}</Text>}
          </Stack>
          {/* TODO: Replace mock values with real usage totals */}
          <Text size="sm" variant="muted">
            {t('Total cost: $(mock) | (mock)m tokens')}
          </Text>
          {isMetricStrategy ? (
            <Tooltip
              skipWrapper
              disabled={!monitorsById || config.monitorIds.length === 0}
              aria-label={t('Monitors')}
              title={
                <Text as="div" align="left">
                  <Stack gap="xs" align="start">
                    {(config.monitorIds.length >= MAX_TOOLTIP_MONITORS
                      ? config.monitorIds.slice(0, MAX_TOOLTIP_MONITORS - 1)
                      : config.monitorIds
                    ).map(monitorId => {
                      const id = String(monitorId);
                      return (
                        <Container key={id}>
                          <MonitorLink
                            to={makeMonitorDetailsPathname(organization.slug, id)}
                            onClick={event => event.stopPropagation()}
                          >
                            {monitorsById?.get(id)?.name ?? id}
                          </MonitorLink>
                        </Container>
                      );
                    })}
                    {config.monitorIds.length >= MAX_TOOLTIP_MONITORS && (
                      <Container>
                        {tn(
                          '+%s more',
                          '+%s more',
                          config.monitorIds.length - (MAX_TOOLTIP_MONITORS - 1)
                        )}
                      </Container>
                    )}
                  </Stack>
                </Text>
              }
            >
              <Flex align="center" gap="sm" alignSelf="start">
                <IconSiren size="sm" variant="muted" />
                <Text size="sm" variant="muted">
                  {config.monitorIds.length === 0
                    ? t('No monitors')
                    : tn('%s monitor', '%s monitors', config.monitorIds.length)}
                </Text>
              </Flex>
            </Tooltip>
          ) : projectSlugs[0] === 'all' ? (
            <Flex align="center" gap="sm">
              <IconAllProjects size="sm" variant="muted" />
              <Text size="sm" variant="muted">
                {t('All projects')}
              </Text>
            </Flex>
          ) : projectSlugs.length === 0 ? (
            <Text size="sm" variant="muted">
              {t('No projects')}
            </Text>
          ) : (
            <Flex align="center" gap="sm">
              <ProjectList
                projectSlugs={projectSlugs}
                maxVisibleProjects={MAX_VISIBLE_PROJECTS}
                disableLinks
              />
              <Container flex="1" minWidth={0}>
                <Text size="sm" variant="muted" wordBreak="break-word">
                  {projectSlugs.slice(0, MAX_VISIBLE_PROJECTS).join(', ')}
                  {projectSlugs.length > MAX_VISIBLE_PROJECTS && (
                    <Fragment>
                      {' '}
                      <InfoText
                        title={projectSlugs.slice(MAX_VISIBLE_PROJECTS).join(', ')}
                      >
                        {tn(
                          '+%s more',
                          '+%s more',
                          projectSlugs.length - MAX_VISIBLE_PROJECTS
                        )}
                      </InfoText>
                    </Fragment>
                  )}
                </Text>
              </Container>
            </Flex>
          )}
        </CardStack>
      </CardLink>
    </Container>
  );
}

const MonitorLink = styled(Link)`
  &:hover {
    text-decoration: underline;
  }
`;

const CardLink = styled(Link)`
  display: grid;
  min-width: 0;
  color: inherit;

  &:hover {
    color: inherit;
  }
`;

const CardStack = styled(Stack)`
  &:hover {
    background: ${p => p.theme.tokens.interactive.transparent.neutral.background.hover};
  }
`;
