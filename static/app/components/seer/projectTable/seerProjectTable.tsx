import {Fragment, useState} from 'react';
import {css} from '@emotion/react';
import {IconAdd} from '@sentry/icons/add';
import {IconSearch} from '@sentry/icons/search';
import {
  infiniteQueryOptions,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import {debounce, parseAsStringLiteral, parseAsString, useQueryState} from 'nuqs';

import SeerConfigConnect2 from 'sentry-images/spot/seer-config-connect-2.svg';

import {Button} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {AutoSaveForm} from '@sentry/scraps/form';
import {Image} from '@sentry/scraps/image';
import {InputGroup} from '@sentry/scraps/input';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {useModal} from '@sentry/scraps/modal/store';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import type {TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {CodingAgentProvider} from 'sentry/components/events/autofix/types';
import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {InfiniteTable} from 'sentry/components/infiniteTable/infiniteTable';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {MutableSearch} from 'sentry/components/searchSyntax/mutableSearch';
import {t, tct} from 'sentry/locale';
import {useFetchAllPages} from 'sentry/utils/api/apiFetch';
import {parseQueryKey} from 'sentry/utils/api/apiQueryKey';
import {ListItemSelectCheckbox} from 'sentry/utils/list/listItemSelectCheckbox';
import {ListItemCheckboxProvider} from 'sentry/utils/list/useListItemCheckboxState';
import {useProjectsById} from 'sentry/utils/project/useProjectsById';
import {useShowAutomationSteps} from 'sentry/utils/seer/automationSteps';
import {isTokenBilledSeerEnabled} from 'sentry/utils/seer/isTokenBilledSeerEnabled';
import {useShowOpenPrs} from 'sentry/utils/seer/openPrs';
import {
  seerAgentIntegrationsSelectQueryOptions,
  knownAgentIntegrationsQueryOptions,
  coalesePreferredAgent,
  NON_GITHUB_HANDOFF_WARNING,
  seerAgentProviderNameSelectQueryOptions,
} from 'sentry/utils/seer/preferredAgent';
import {NON_GITHUB_PR_ITERATION_WARNING} from 'sentry/utils/seer/prIteration';
import {
  fetchProjectHasNonGithubRepo,
  isGitHubDotComProvider,
  prefetchAllSeerProjectRepos,
} from 'sentry/utils/seer/seerProjectRepos';
import {
  getMutateSeerProjectSettingsOptions,
  getMutateSeerProjectsSettingsOptions,
  getInfiniteSeerProjectsSettingsQueryOptions,
  seerProjectSettingsSchema,
} from 'sentry/utils/seer/seerProjectSettings';
import {
  coaleseStoppingPoint,
  useStoppingPointSelectOptions,
} from 'sentry/utils/seer/stoppingPoint';
import type {AgentIntegration, AutofixAgentSelectOption} from 'sentry/utils/seer/types';
import {useCanWriteSettings} from 'sentry/utils/seer/useCanWriteSettings';
import {parseAsSort} from 'sentry/utils/url/parseAsSort';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';

import {ProjectTableHeader} from './seerProjectTableHeader';

const estimateSize = () => 41;

const TABLE_COLUMNS: TableColumnConfig[] = [
  {key: 'select', width: 'max-content'},
  {key: 'project', width: '2fr'},
  {key: 'repos', width: '74px'},
  {key: 'fixes', width: '1fr'},
  {key: 'automation_steps', width: '1fr'},
  {key: 'pr_iteration', width: 'max-content'},
];

function getTableColumns({
  showAutomationSteps,
  showOpenPrs,
}: {
  showAutomationSteps: boolean;
  showOpenPrs: boolean;
}): TableColumnConfig[] {
  return TABLE_COLUMNS.flatMap(column => {
    if (column.key !== 'automation_steps') {
      return [column];
    }
    return [
      ...(showAutomationSteps ? [column] : []),
      ...(showOpenPrs ? [{key: 'open_prs', width: 'max-content'}] : []),
    ];
  });
}

export function SeerProjectTable() {
  const queryClient = useQueryClient();
  const location = useLocation();
  const organization = useOrganization();
  const canWrite = useCanWriteSettings();

  // Each row control is a form that keeps its own copy of the saved value, and
  // once it has been used it stops picking up new values from the list. So after
  // a bulk edit we bump this number, which is used as the row forms' `key`: React
  // then replaces them with fresh forms that read the new values. Single-row
  // saves don't bump it, so a row keeps its form (and its error handling) while
  // its own save is in flight.
  const [bulkEditVersion, setBulkEditVersion] = useState(0);

  // Query Values
  const [agentFilter, setAgentFilter] = useQueryState(
    'agent',
    parseAsStringLiteral([
      'all',
      'seer',
      ...Object.values(CodingAgentProvider), // we will accept copilot here, but it's filtered from the dropdown options
    ]).withDefault('all')
  );
  const [searchTerm, setSearchTerm] = useQueryState(
    'name',
    parseAsString.withDefault('')
  );
  const [sortBy, setSort] = useQueryState(
    'sortBy',
    parseAsSort.withDefault({field: 'name', kind: 'asc'})
  );

  // Supporting fetch calls
  const projectsById = useProjectsById();
  const {data: knownAgentProviders = []} = useQuery(
    seerAgentProviderNameSelectQueryOptions({organization})
  );
  const {data: knownAgents} = useQuery(
    knownAgentIntegrationsQueryOptions({organization})
  );
  const {data: agentSelectOptions = []} = useQuery(
    seerAgentIntegrationsSelectQueryOptions({organization})
  );
  const stoppingPointOptions = useStoppingPointSelectOptions();
  const showOpenPrs = useShowOpenPrs();
  const showAutomationSteps = useShowAutomationSteps();
  const columns = getTableColumns({showAutomationSteps, showOpenPrs});

  const bulkEdit = useMutation({
    ...getMutateSeerProjectsSettingsOptions({
      organization,
      projectsById,
      queryClient,
      knownAgents,
    }),
    onSuccess: () => setBulkEditVersion(version => version + 1),
  });

  // Row controls are locked while a bulk edit is saving, so no row save can still
  // be running when the forms are replaced. The header does the reverse.
  const isRowDisabled = !canWrite || bulkEdit.isPending;

  // Main fetch call
  const mutableSearch = MutableSearch.fromQueryObject({
    reposCount: '>0',
    agent: agentFilter === 'all' ? undefined : agentFilter,
    name: searchTerm,
  });
  const queryOptions = infiniteQueryOptions({
    ...getInfiniteSeerProjectsSettingsQueryOptions({
      organization,
      query: {per_page: 25, query: mutableSearch, sortBy},
    }),
    select: ({pages}) => pages.flatMap(page => page.json),
  });
  const result = useInfiniteQuery(queryOptions);
  useFetchAllPages({result});
  const {data, isPending, isError, error, hasNextPage} = result;

  if (
    !isError &&
    !isPending &&
    data?.length === 0 &&
    !hasNextPage &&
    searchTerm === '' &&
    agentFilter === 'all'
  ) {
    return (
      <Container display="flex" padding="2xl" borderColor="primary" radius="md">
        <Flex flexGrow={1} justify="center">
          <Flex align="center" justify="center" gap="2xl">
            <Flex>
              <Image src={SeerConfigConnect2} alt="" height="132px" />
            </Flex>
            <Stack gap="xl" maxWidth="330px">
              <Heading as="h3" size="lg">
                {t('Enable Autofix on a Project')}
              </Heading>
              <Text variant="muted" size="md">
                {isTokenBilledSeerEnabled(organization)
                  ? t('Link a repository to a project so Seer can read your code.')
                  : t(
                      'Add projects here in order to enable Autofix. Each project must be associated with a repository in order for Autofix to work.'
                    )}
              </Text>
              <Flex>
                <AddProjectButton disabled={!canWrite} />
              </Flex>
            </Stack>
          </Flex>
        </Flex>
      </Container>
    );
  }

  return (
    <Fragment>
      <Stack>
        <Flex gap="md" wrap="wrap">
          {agentSelectOptions.length ? (
            <CompactSelect
              trigger={triggerProps => (
                <OverlayTrigger.Button {...triggerProps} size="md" prefix={t('Agent')}>
                  {triggerProps.children}
                </OverlayTrigger.Button>
              )}
              options={[{value: 'all', label: t('All')}, ...knownAgentProviders]}
              onChange={option => setAgentFilter(option.value)}
              value={agentFilter ?? 'all'}
            />
          ) : null}
          <InputGroup style={{flex: 1}}>
            <InputGroup.LeadingItems disablePointerEvents>
              <IconSearch />
            </InputGroup.LeadingItems>
            <InputGroup.Input
              size="md"
              placeholder={t('Search')}
              value={searchTerm}
              onChange={e =>
                setSearchTerm(e.target.value, {limitUrlUpdates: debounce(125)})
              }
            />
          </InputGroup>
          <AddProjectButton disabled={!canWrite} />
        </Flex>
      </Stack>
      <ListItemCheckboxProvider
        hits={data?.length ?? 0}
        knownIds={data?.map(item => String(item.projectId)) ?? []}
        endpointOptions={parseQueryKey(queryOptions.queryKey).options}
      >
        <InfiniteTable.Table columns={columns}>
          <ProjectTableHeader
            settings={data ?? []}
            sort={sortBy}
            onSortClick={setSort}
            mutableSearch={mutableSearch}
            bulkEdit={bulkEdit}
          />

          {isPending ? (
            <InfiniteTable.Status>
              <LoadingIndicator />
            </InfiniteTable.Status>
          ) : isError ? (
            <InfiniteTable.Status>
              <LoadingError message={error?.message} />
            </InfiniteTable.Status>
          ) : data.length === 0 ? (
            <InfiniteTable.Status>
              {searchTerm
                ? agentFilter === 'all'
                  ? tct('No projects found matching [searchTerm]', {
                      searchTerm: <code>{searchTerm}</code>,
                    })
                  : tct('No projects found matching [searchTerm] with [agentFilter]', {
                      searchTerm: <code>{searchTerm}</code>,
                      agentFilter: <code>{agentFilter}</code>,
                    })
                : agentFilter === 'all'
                  ? t('No projects found')
                  : tct('No projects found with [agentFilter]', {
                      agentFilter: <code>{agentFilter}</code>,
                    })}
            </InfiniteTable.Status>
          ) : (
            <Fragment>
              <InfiniteTable.Body
                estimateSize={estimateSize}
                queryResult={result}
                select={_ => _ ?? []}
              >
                {item => (
                  <InfiniteTable.Row>
                    <InfiniteTable.RowCell>
                      <ListItemSelectCheckbox
                        htmlPrefix="seer-project-settings"
                        value={String(item.projectId)}
                      />
                    </InfiniteTable.RowCell>
                    <InfiniteTable.RowCell>
                      <Link
                        to={{
                          pathname: `/settings/${organization.slug}/seer/projects/${item.projectSlug}/`,
                          query: location.query,
                        }}
                      >
                        <ProjectBadge
                          disableLink
                          project={
                            projectsById.get(item.projectId) ?? {slug: item.projectSlug}
                          }
                          avatarSize={16}
                        />
                      </Link>
                    </InfiniteTable.RowCell>
                    <InfiniteTable.RowCell justify="end">
                      <Text tabular>{item.reposCount}</Text>
                    </InfiniteTable.RowCell>
                    <InfiniteTable.RowCell overflow="visible">
                      <AgentSelectCell
                        key={bulkEditVersion}
                        projectSlug={item.projectSlug}
                        initialValue={coalesePreferredAgent(
                          item.agent,
                          item.integrationId
                        )}
                        agentSelectOptions={agentSelectOptions}
                        knownAgents={knownAgents}
                        disabled={isRowDisabled}
                      />
                    </InfiniteTable.RowCell>
                    {showAutomationSteps && (
                      <InfiniteTable.RowCell>
                        <Stack align="stretch" flex="1">
                          <AutoSaveForm
                            key={bulkEditVersion}
                            name="stoppingPoint"
                            schema={seerProjectSettingsSchema}
                            initialValue={coaleseStoppingPoint(
                              item.stoppingPoint,
                              item.automationTuning
                            )}
                            mutationOptions={getMutateSeerProjectSettingsOptions({
                              organization,
                              project: {slug: item.projectSlug},
                              queryClient,
                            })}
                          >
                            {field => (
                              <field.Select
                                disabled={isRowDisabled}
                                menuPortalTarget={document.body}
                                onChange={field.handleChange}
                                options={stoppingPointOptions}
                                size="xs"
                                value={field.state.value}
                              />
                            )}
                          </AutoSaveForm>
                        </Stack>
                      </InfiniteTable.RowCell>
                    )}
                    {showOpenPrs && (
                      <InfiniteTable.RowCell>
                        <AutoSaveForm
                          key={bulkEditVersion}
                          name="openPrs"
                          schema={seerProjectSettingsSchema}
                          initialValue={item.openPrs}
                          mutationOptions={getMutateSeerProjectSettingsOptions({
                            organization,
                            project: {slug: item.projectSlug},
                            queryClient,
                          })}
                        >
                          {field => (
                            <field.Switch
                              aria-label={t('Open PRs for %s', item.projectSlug)}
                              checked={field.state.value}
                              disabled={isRowDisabled}
                              onChange={field.handleChange}
                              size="sm"
                            />
                          )}
                        </AutoSaveForm>
                      </InfiniteTable.RowCell>
                    )}
                    <InfiniteTable.RowCell>
                      <Stack align="stretch" flex="1">
                        <PrIterationSwitchCell
                          key={bulkEditVersion}
                          projectSlug={item.projectSlug}
                          initialValue={item.prIteration}
                          disabled={isRowDisabled}
                          repoProviders={item.repoProviders}
                        />
                      </Stack>
                    </InfiniteTable.RowCell>
                  </InfiniteTable.Row>
                )}
              </InfiniteTable.Body>
              <InfiniteTable.LoadingRow queryResult={result} />
            </Fragment>
          )}
        </InfiniteTable.Table>
      </ListItemCheckboxProvider>
    </Fragment>
  );
}

interface AgentSelectCellProps {
  agentSelectOptions: Array<{label: string; value: AutofixAgentSelectOption}>;
  disabled: boolean;
  initialValue: AutofixAgentSelectOption;
  knownAgents: AgentIntegration[] | undefined;
  projectSlug: string;
}

function AgentSelectCell({
  agentSelectOptions,
  disabled,
  initialValue,
  knownAgents,
  projectSlug,
}: AgentSelectCellProps) {
  const organization = useOrganization();
  const queryClient = useQueryClient();

  return (
    <AutoSaveForm
      name="agentOption"
      schema={seerProjectSettingsSchema}
      initialValue={initialValue}
      mutationOptions={getMutateSeerProjectSettingsOptions({
        organization,
        project: {slug: projectSlug},
        queryClient,
        knownAgents,
      })}
    >
      {field => (
        <field.Select
          disabled={disabled}
          menuPortalTarget={document.body}
          multiple={false}
          onOpenChange={isOpen => {
            if (!isOpen) {
              return;
            }
            // Warm the cache so the on-change check below usually resolves from
            // cache instead of blocking on a fetch.
            void prefetchAllSeerProjectRepos({
              organization,
              project: {slug: projectSlug},
              queryClient,
            });
          }}
          onChange={async newValue => {
            // Coding-agent handoff only works for GitHub repos. Verify before
            // committing so a project with any non-GitHub repo stays on Seer
            // (and nothing is persisted).
            if (newValue !== 'seer') {
              let hasNonGithubRepo: boolean;
              try {
                hasNonGithubRepo = await fetchProjectHasNonGithubRepo({
                  organization,
                  project: {slug: projectSlug},
                  queryClient,
                });
              } catch {
                toast.error(t('Could not verify repositories. Please try again.'));
                return;
              }
              if (hasNonGithubRepo) {
                toast.error(NON_GITHUB_HANDOFF_WARNING);
                return;
              }
            }
            field.handleChange(newValue);
            field.handleBlur();
          }}
          options={agentSelectOptions}
          size="xs"
          value={field.state.value}
        />
      )}
    </AutoSaveForm>
  );
}

interface PrIterationSwitchCellProps {
  disabled: boolean;
  initialValue: boolean;
  projectSlug: string;
  repoProviders: string[] | undefined;
}

function PrIterationSwitchCell({
  disabled,
  initialValue,
  projectSlug,
  repoProviders,
}: PrIterationSwitchCellProps) {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  // Auto-Iterate only runs on github.com PRs. Older responses don't list the
  // providers, so the control stays available until they do.
  const unavailable =
    repoProviders !== undefined && !repoProviders.some(isGitHubDotComProvider);

  return (
    <AutoSaveForm
      name="prIteration"
      schema={seerProjectSettingsSchema}
      initialValue={initialValue}
      mutationOptions={getMutateSeerProjectSettingsOptions({
        organization,
        project: {slug: projectSlug},
        queryClient,
      })}
    >
      {field => (
        <field.Switch
          aria-label={t('Auto-iterate on PRs for %s', projectSlug)}
          checked={unavailable ? false : field.state.value}
          disabled={unavailable ? NON_GITHUB_PR_ITERATION_WARNING : disabled}
          onChange={field.handleChange}
          size="sm"
        />
      )}
    </AutoSaveForm>
  );
}

function AddProjectButton({disabled}: {disabled: boolean}) {
  const {openModal} = useModal();

  const [isLoadingModal, setIsLoadingModal] = useState(false);

  return (
    <Button
      variant="primary"
      size="md"
      onClick={async () => {
        setIsLoadingModal(true);
        // oxlint-disable-next-line react/todo
        try {
          const {ProjectAddRepoModal} =
            // oxlint-disable-next-line react/todo
            await import('sentry/components/seer/projectAddRepoModal/projectAddRepoModal');

          openModal(
            deps => <ProjectAddRepoModal {...deps} title={t('Add Project to Autofix')} />,
            {
              modalCss: css`
                width: 700px;
              `,
            }
          );
        } finally {
          setIsLoadingModal(false);
        }
      }}
      icon={<IconAdd />}
      busy={isLoadingModal}
      disabled={disabled || isLoadingModal}
    >
      {t('Add Project')}
    </Button>
  );
}
