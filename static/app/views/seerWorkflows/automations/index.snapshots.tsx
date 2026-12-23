import {MetricDetectorFixture} from 'sentry-fixture/detectors';
import {MemberFixture} from 'sentry-fixture/member';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';
import {SeerWorkflowConfigFixture} from 'sentry-fixture/seerWorkflowConfig';
import {UserFixture} from 'sentry-fixture/user';

import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import type {User} from 'sentry/types/user';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {memberUsersQueryOptions} from 'sentry/utils/members/shared';
import {
  AutomationsList,
  type AutomationConfig,
} from 'sentry/views/seerWorkflows/automations';

import {useFetchConfigs} from './hooks/configs';
import {useMonitorsById} from './hooks/useMonitorsById';
import {
  AutomationSnapshotFrame,
  freezeSnapshotTime,
  loadSnapshotProjects,
  makeSnapshotQueryClient,
  SNAPSHOT_TAGS,
  snapshotOrganization,
} from './snapshotTestUtils';

jest.mock('sentry/views/seerWorkflows/automations/hooks/configs');
jest.mock('sentry/views/seerWorkflows/automations/hooks/useMonitorsById');

const creator = UserFixture({id: '7', name: 'Jane Bloggs', email: 'jane@example.com'});

const PROJECTS = [
  ProjectFixture({id: '1', slug: 'frontend', platform: 'javascript-react'}),
  ProjectFixture({id: '2', slug: 'backend', platform: 'python-django'}),
  ProjectFixture({id: '3', slug: 'checkout-service', platform: 'go'}),
  ProjectFixture({id: '4', slug: 'inventory-sync-worker', platform: 'ruby'}),
  ProjectFixture({id: '5', slug: 'mobile-ios', platform: 'apple-ios'}),
];

const MONITORS = new Map(
  ['11', '12', '13', '14', '15', '16', '17'].map(id => [
    id,
    MetricDetectorFixture({id, name: `Checkout latency ${id}`}),
  ])
);

const CONFIGS = {
  'scheduled-project-scopes': [
    SeerWorkflowConfigFixture({id: '1', projects: [-1]}),
    SeerWorkflowConfigFixture({id: '2', projects: []}),
    SeerWorkflowConfigFixture({id: '3', projects: [1]}),
    SeerWorkflowConfigFixture({id: '4', projects: [1, 2, 3, 4, 5]}),
  ],
  'metric-monitor-counts': [
    SeerWorkflowConfigFixture({
      id: '1',
      strategy: 'breached_metric_investigation',
      monitorIds: [],
    }),
    SeerWorkflowConfigFixture({
      id: '2',
      strategy: 'breached_metric_investigation',
      monitorIds: [11],
    }),
    SeerWorkflowConfigFixture({
      id: '3',
      strategy: 'breached_metric_investigation',
      monitorIds: [11, 12, 13, 14, 15, 16, 17],
    }),
  ],
  'paused-and-ownership': [
    SeerWorkflowConfigFixture({id: '1', enabled: false, projects: [-1]}),
    SeerWorkflowConfigFixture({
      id: '2',
      strategy: 'breached_metric_investigation',
      enabled: false,
      monitorIds: [11, 12],
      createdBy: creator.id,
    }),
    SeerWorkflowConfigFixture({
      id: '3',
      strategy: 'breached_metric_investigation',
      monitorIds: [11],
      createdBy: creator.id,
    }),
    SeerWorkflowConfigFixture({id: '4', nextFireAt: null, projects: [-1]}),
  ],
  'long-and-unknown-content': [
    SeerWorkflowConfigFixture({
      id: '1',
      strategy: 'breached_metric_investigation',
      name: 'Investigate every checkout, payments and inventory metric breach',
      monitorIds: [11, 12],
      createdBy: creator.id,
    }),
    SeerWorkflowConfigFixture({
      id: '2',
      name: 'Averyveryveryverylongautomationnamewithoutanyspacesatallinit',
      projects: [3, 4, 5],
    }),
    SeerWorkflowConfigFixture({id: '3', strategy: 'not_a_known_strategy'}),
    SeerWorkflowConfigFixture({id: '4', strategy: 'duplicate_monitors', projects: [2]}),
  ],
} satisfies Record<string, AutomationConfig[]>;

function renderList(
  width: number,
  {
    configs,
    searchParams,
  }: {configs: AutomationConfig[]; searchParams?: Record<string, string>}
) {
  jest
    .mocked(useFetchConfigs)
    .mockReturnValue({
      data: {json: {configs}, headers: {}},
      isPending: false,
      isLoadingError: false,
      refetch: jest.fn(),
    } as unknown as ReturnType<typeof useFetchConfigs>);
  jest
    .mocked(useMonitorsById)
    .mockReturnValue({data: MONITORS} as ReturnType<typeof useMonitorsById>);

  const queryClient = makeSnapshotQueryClient([
    [
      apiOptions.as<User>()('/organizations/$organizationIdOrSlug/users/$userId/', {
        path: {organizationIdOrSlug: snapshotOrganization.slug, userId: '7'},
        staleTime: Infinity,
      }).queryKey,
      {json: creator, headers: {}},
    ],
    [
      memberUsersQueryOptions({orgSlug: snapshotOrganization.slug}).queryKey,
      {json: [MemberFixture({user: creator})], headers: {}},
    ],
    [
      memberUsersQueryOptions({orgSlug: snapshotOrganization.slug, ids: ['7']}).queryKey,
      {json: [MemberFixture({user: creator})], headers: {}},
    ],
  ]);

  return (
    <AutomationSnapshotFrame
      width={width}
      queryClient={queryClient}
      searchParams={searchParams}
    >
      <AutomationsList />
    </AutomationSnapshotFrame>
  );
}

describe('AutomationsList', () => {
  freezeSnapshotTime();

  loadSnapshotProjects(PROJECTS);

  beforeAll(() => {
    PageFiltersStore.onInitializeUrlState(
      PageFiltersFixture({projects: [ALL_ACCESS_PROJECTS]})
    );
    // SSR reads the store's initial state, which has no selection
    jest
      .spyOn(PageFiltersStore, 'getInitialState')
      .mockImplementation(PageFiltersStore.getState);
  });

  for (const [name, configs] of Object.entries(CONFIGS)) {
    it.snapshot(name, () => renderList(1280, {configs}), {
      viewport: 1280,
      tags: SNAPSHOT_TAGS,
    });
  }

  it.snapshot(
    'all-filters-set',
    () =>
      renderList(1280, {
        configs: CONFIGS['long-and-unknown-content'].slice(0, 1),
        searchParams: {
          createdBy: '7',
          query: 'checkout',
          type: 'breached_metric_investigation',
          lastRun: 'never',
        },
      }),
    {viewport: 1280, tags: SNAPSHOT_TAGS}
  );

  it.snapshot(
    'no-matches',
    () => renderList(1280, {configs: [], searchParams: {query: 'zzz'}}),
    {viewport: 1280, tags: SNAPSHOT_TAGS}
  );

  it.snapshot(
    'long-and-unknown-content',
    () => renderList(360, {configs: CONFIGS['long-and-unknown-content']}),
    {viewport: 360, tags: SNAPSHOT_TAGS}
  );
});
