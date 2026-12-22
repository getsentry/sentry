import {Fragment} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {DetailedProjectFixture, ProjectFixture} from 'sentry-fixture/project';
import {ProjectFiltersFixture} from 'sentry-fixture/projectFilters';
import {TombstonesFixture} from 'sentry-fixture/tombstones';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {GlobalModal} from '@sentry/scraps/modal';

import {ConfigStore} from 'sentry/stores/configStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import ProjectFilters from 'sentry/views/settings/project/projectFilters';

import type {CustomInboundFilterEditor} from './customFilterModal';

// The custom filter modal saves through the query client of the tree it renders
// in, so it mounts next to the page instead of in a render of its own.
function ProjectFiltersWithModal() {
  return (
    <Fragment>
      <GlobalModal />
      <ProjectFilters />
    </Fragment>
  );
}

describe('ProjectFilters', () => {
  const {organization, project} = initializeOrg();
  const PROJECT_URL = `/projects/${organization.slug}/${project.slug}/`;

  const getFilterEndpoint = (filter: string) => `${PROJECT_URL}filters/${filter}/`;

  const createFilterMock = (
    filter: string,
    options: Parameters<typeof MockApiClient.addMockResponse>[0] = {}
  ) =>
    MockApiClient.addMockResponse({
      url: getFilterEndpoint(filter),
      method: 'PUT',
      ...options,
    });

  const initialRouterConfig = {
    location: {
      pathname: `/settings/${organization.slug}/projects/${project.slug}/filters/data-filters/`,
    },
    route: '/settings/:orgId/projects/:projectId/filters/',
    children: [{path: ':filterType/'}],
  };

  const CUSTOM_INBOUND_FILTERS_URL = `${PROJECT_URL}custom-inbound-filters/`;
  const VALIDATE_URL = `${CUSTOM_INBOUND_FILTERS_URL}validate/`;

  const inboundFiltersV2Org = OrganizationFixture({
    ...organization,
    features: ['inbound-filters-v2', 'inbound-filters-v2-ui'],
  });

  const nameSuggestionOrg = OrganizationFixture({
    ...inboundFiltersV2Org,
    features: [...inboundFiltersV2Org.features, 'inbound-filters-name-suggestion'],
  });

  type CustomInboundFilter = {
    active: boolean;
    conditions: Array<{type: string; value: string[]; operator?: string}>;
    dateCreated: string;
    dateUpdated: string;
    id: string;
    name: string | null;
    updatedBy: CustomInboundFilterEditor | null;
    dataType?: string;
    legacyFilter?: string;
    notes?: string | null;
  };

  function CustomInboundFilterFixture(
    params: Partial<CustomInboundFilter> = {}
  ): CustomInboundFilter {
    return {
      id: '1',
      name: 'A filter',
      active: true,
      dataType: 'error',
      conditions: [{type: 'error_message', value: ['*Error*']}],
      dateCreated: '2024-01-01T00:00:00Z',
      dateUpdated: '2024-01-01T00:00:00Z',
      updatedBy: null,
      ...params,
    };
  }

  // Types a search query into the modal's condition builder. Paste commits every
  // token at once. Escape would close the modal, so the key menu stays open.
  async function enterConditions(query: string) {
    await userEvent.click(
      screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-1)!
    );
    await userEvent.paste(query);
  }

  // Custom filters are a plan feature; the table only takes writes with it.
  const businessProject = ProjectFixture({
    ...project,
    features: ['custom-inbound-filters'],
  });

  function renderInboundFilters(
    filters: CustomInboundFilter[],
    renderedProject: typeof project = businessProject,
    renderedOrganization: typeof organization = inboundFiltersV2Org
  ) {
    MockApiClient.addMockResponse({url: CUSTOM_INBOUND_FILTERS_URL, body: filters});
    const result = render(<ProjectFiltersWithModal />, {
      organization: renderedOrganization,
      outletContext: {project: renderedProject},
      initialRouterConfig,
    });
    return result;
  }

  function renderComponent() {
    return render(<ProjectFilters />, {
      organization,
      outletContext: {project},
      initialRouterConfig,
    });
  }

  beforeEach(() => {
    jest.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(1600);
    MockApiClient.clearMockResponses();
    ProjectsStore.loadInitialData([project]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/stats_v2/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: PROJECT_URL,
      body: DetailedProjectFixture({slug: project.slug}),
    });

    MockApiClient.addMockResponse({
      url: `${PROJECT_URL}filters/`,
      body: ProjectFiltersFixture(),
    });

    MockApiClient.addMockResponse({
      url: `${PROJECT_URL}tombstones/`,
      body: TombstonesFixture(),
    });
  });

  afterEach(() => {
    ConfigStore.set('customerDomain', null);
  });

  it.each(['shared', 'organization'])(
    'links to both filter tabs on the %s domain',
    domain => {
      const isOrgDomain = domain === 'organization';
      if (isOrgDomain) {
        ConfigStore.set('customerDomain', {
          subdomain: organization.slug,
          organizationUrl: `https://${organization.slug}.sentry.io`,
          sentryUrl: 'https://sentry.io',
        });
      }
      const basePath = `/settings/${isOrgDomain ? '' : `${organization.slug}/`}projects/${project.slug}/filters/`;

      render(<ProjectFilters />, {
        organization,
        outletContext: {
          project: ProjectFixture({...project, features: ['discard-groups']}),
        },
        initialRouterConfig: {
          ...initialRouterConfig,
          route: isOrgDomain
            ? '/settings/projects/:projectId/filters/'
            : initialRouterConfig.route,
          location: {pathname: `${basePath}discarded-groups/`},
        },
      });

      expect(screen.getByRole('tab', {name: 'Data Filters'})).toHaveAttribute(
        'href',
        `${basePath}data-filters/`
      );
      expect(screen.getByRole('tab', {name: 'Discarded Issues'})).toHaveAttribute(
        'href',
        `${basePath}discarded-groups/`
      );
    }
  );

  it('has browser extensions enabled initially', async () => {
    renderComponent();

    const filter = 'browser-extensions';
    const mock = createFilterMock(filter, {asyncDelay: 100});

    const control = await screen.findByRole('checkbox', {
      name: 'Filter out errors known to be caused by browser extensions',
    });

    expect(control).toBeChecked();
    await userEvent.click(control);
    expect(control).not.toBeChecked();

    expect(mock).toHaveBeenCalledWith(
      getFilterEndpoint(filter),
      expect.objectContaining({method: 'PUT', data: {active: false}})
    );
    await waitFor(() => {
      expect(
        screen.queryByRole('status', {name: `Saving ${filter}`})
      ).not.toBeInTheDocument();
    });
    expect(control).not.toBeChecked();
  });

  it('can toggle filters: localhost, web crawlers', async () => {
    renderComponent();

    const FILTERS = {
      localhost: 'Filter out events coming from localhost',
      'web-crawlers': 'Filter out known web crawlers',
    };

    await screen.findByText('Filters');

    for (const filter of Object.keys(FILTERS)) {
      const mock = createFilterMock(filter);

      await userEvent.click(
        screen.getByRole('checkbox', {name: FILTERS[filter as keyof typeof FILTERS]})
      );
      expect(mock).toHaveBeenCalledWith(
        getFilterEndpoint(filter),
        expect.objectContaining({method: 'PUT', data: {active: true}})
      );
    }
  });

  it('keeps project option filters toggled after autosave resets', async () => {
    renderComponent();

    const updatedProject = DetailedProjectFixture({
      slug: project.slug,
      options: {'filters:chunk-load-error': true},
    });

    const mock = MockApiClient.addMockResponse({
      url: PROJECT_URL,
      method: 'PUT',
      asyncDelay: 100,
      body: updatedProject,
    });

    MockApiClient.addMockResponse({url: PROJECT_URL, body: updatedProject});

    const control = await screen.findByRole('checkbox', {
      name: 'Filter out ChunkLoadError(s)',
    });
    expect(control).not.toBeChecked();

    await userEvent.click(control);
    expect(control).toBeChecked();

    expect(mock).toHaveBeenCalledWith(
      PROJECT_URL,
      expect.objectContaining({
        method: 'PUT',
        data: {options: {'filters:chunk-load-error': true}},
      })
    );
    await waitFor(() => {
      expect(
        screen.queryByRole('status', {name: 'Saving filters:chunk-load-error'})
      ).not.toBeInTheDocument();
    });
    expect(control).toBeChecked();
  });

  it('has correct legacy browsers selected', async () => {
    renderComponent();

    expect(
      await screen.findByRole('checkbox', {
        name: 'Internet Explorer Version 11 and lower',
      })
    ).toBeChecked();

    expect(
      await screen.findByRole('checkbox', {name: 'Safari Version 15 and lower'})
    ).toBeChecked();

    expect(
      screen.getByRole('checkbox', {name: 'Firefox Version 110 and lower'})
    ).not.toBeChecked();
  });

  it('can toggle legacy browser', async () => {
    renderComponent();

    const filter = 'legacy-browsers';
    const mock = createFilterMock(filter, {asyncDelay: 100});
    const firefoxToggle = await screen.findByRole('checkbox', {
      name: 'Firefox Version 110 and lower',
    });

    await userEvent.click(firefoxToggle);
    expect(firefoxToggle).toBeChecked();
    expect(
      await screen.findByRole('status', {name: 'Saving legacy-browsers'})
    ).toBeInTheDocument();
    expect(mock.mock.calls[0][0]).toBe(getFilterEndpoint(filter));
    expect(Array.isArray(mock.mock.calls[0][1].data.subfilters)).toBe(true);
    expect(mock.mock.calls[0][1].data.subfilters.toSorted()).toEqual([
      'firefox',
      'ie',
      'safari',
    ]);
    await waitFor(() => {
      expect(
        screen.queryByRole('status', {name: 'Saving legacy-browsers'})
      ).not.toBeInTheDocument();
    });
    expect(firefoxToggle).toBeChecked();

    // Toggle filter off
    await userEvent.click(firefoxToggle);
    expect(firefoxToggle).not.toBeChecked();
    expect(mock.mock.calls[1][1].data.subfilters.toSorted()).toEqual(['ie', 'safari']);
    await waitFor(() => {
      expect(
        screen.queryByRole('status', {name: 'Saving legacy-browsers'})
      ).not.toBeInTheDocument();
    });
    expect(firefoxToggle).not.toBeChecked();
  });

  it('can toggle all/none for legacy browser', async () => {
    renderComponent();

    const filter = 'legacy-browsers';
    const mock = createFilterMock(filter);

    await userEvent.click(await screen.findByRole('button', {name: 'All'}));
    expect(mock.mock.calls[0][0]).toBe(getFilterEndpoint(filter));
    expect(mock.mock.calls[0][1].data.subfilters.toSorted()).toEqual([
      'android',
      'chrome',
      'edge',
      'firefox',
      'ie',
      'opera',
      'opera_mini',
      'safari',
    ]);

    await userEvent.click(screen.getByRole('button', {name: 'None'}));
    expect(mock.mock.calls[1][1].data.subfilters).toEqual([]);
  });

  it('saves the ip address filter on blur from the filters section', async () => {
    renderComponent();

    const mock = MockApiClient.addMockResponse({url: PROJECT_URL, method: 'PUT'});

    const textbox = await screen.findByRole('textbox', {name: 'IP Addresses'});
    // The IP list works on every plan, so it sits with the built-in filters above
    // the plan-gated custom filters.
    const releases = screen.getByRole('textbox', {name: 'Releases'});
    expect(
      textbox.compareDocumentPosition(releases) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();

    await userEvent.click(textbox);
    await userEvent.paste('test\ntest2');
    expect(mock).not.toHaveBeenCalled();
    await userEvent.tab();

    await waitFor(() => expect(mock).toHaveBeenCalledTimes(1));
    expect(mock.mock.calls[0][0]).toBe(PROJECT_URL);
    expect(mock.mock.calls[0][1].data.options).toEqual({
      'filters:blacklisted_ips': 'test\ntest2',
    });
  });

  it('can cancel custom filter changes', async () => {
    render(<ProjectFilters />, {
      organization,
      outletContext: {project: {...project, features: ['custom-inbound-filters']}},
      initialRouterConfig,
    });

    const textbox = await screen.findByRole('textbox', {name: 'Releases'});
    await userEvent.click(textbox);
    await userEvent.paste('test\ntest2');
    expect(textbox).toHaveValue('test\ntest2');

    await userEvent.click(screen.getByRole('button', {name: 'Cancel'}));

    expect(textbox).toHaveValue('');
  });

  it('shows ip address filter without custom-inbound-filters flag', async () => {
    renderComponent();

    expect(await screen.findByRole('textbox', {name: 'IP Addresses'})).toBeEnabled();
  });

  it('filter by release/error message are not enabled', async () => {
    renderComponent();

    expect(await screen.findByRole('textbox', {name: 'Releases'})).toBeDisabled();
    expect(screen.getByRole('textbox', {name: 'Error Message'})).toBeDisabled();
  });

  it('has custom inbound filters with flag + can change', async () => {
    render(<ProjectFilters />, {
      organization,
      outletContext: {project: {...project, features: ['custom-inbound-filters']}},
      initialRouterConfig,
    });

    expect(await screen.findByRole('textbox', {name: 'Releases'})).toBeEnabled();
    expect(screen.getByRole('textbox', {name: 'Error Message'})).toBeEnabled();

    const mock = MockApiClient.addMockResponse({url: PROJECT_URL, method: 'PUT'});

    await userEvent.click(screen.getByRole('textbox', {name: 'Releases'}));
    await userEvent.paste('release\nrelease2');

    await userEvent.click(screen.getByRole('textbox', {name: 'Error Message'}));
    await userEvent.paste('error\nerror2');
    expect(screen.getByRole('button', {name: 'Cancel'})).toBeEnabled();
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(mock).toHaveBeenCalledTimes(1);
    expect(mock.mock.calls[0][0]).toBe(PROJECT_URL);
    expect(mock.mock.calls[0][1].data.options).toEqual(
      expect.objectContaining({
        'filters:releases': 'release\nrelease2',
        'filters:error_messages': 'error\nerror2',
      })
    );
  });

  it('shows the custom filters table below the built-in filters', async () => {
    const projectWithDiscardGroups = ProjectFixture({
      ...project,
      features: ['discard-groups'],
    });

    MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      body: [
        CustomInboundFilterFixture({id: '1', name: 'Ignore flaky connection errors'}),
        CustomInboundFilterFixture({
          id: '2',
          name: 'Drop debug log spam',
          active: false,
          conditions: [{type: 'log_message', value: ['*DEBUG*']}],
        }),
      ],
    });

    render(<ProjectFilters />, {
      organization: inboundFiltersV2Org,
      outletContext: {project: projectWithDiscardGroups},
      initialRouterConfig,
    });

    expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual([
      'Data Filters',
      'Discarded Issues',
    ]);
    expect(screen.getByRole('tab', {name: 'Data Filters'})).toHaveAttribute(
      'aria-selected',
      'true'
    );

    const table = await screen.findByRole('table');
    for (const column of [
      'Active',
      'Name',
      'Conditions',
      'Created',
      'Edited',
      'Action',
    ]) {
      expect(screen.getByRole('columnheader', {name: column})).toBeInTheDocument();
    }
    expect(screen.getByText('Ignore flaky connection errors')).toBeInTheDocument();
    expect(screen.getByText('Drop debug log spam')).toBeInTheDocument();

    // The built-in filters stay above the table.
    const ipAddresses = screen.getByRole('textbox', {name: 'IP Addresses'});
    expect(
      ipAddresses.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });

  it('hides the custom filters table without the ui flag', async () => {
    const listMock = MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      body: [CustomInboundFilterFixture({id: '1', name: 'A filter'})],
    });
    render(<ProjectFilters />, {
      organization: OrganizationFixture({
        ...organization,
        features: ['inbound-filters-v2'],
      }),
      outletContext: {project},
      initialRouterConfig,
    });

    expect(
      await screen.findByRole('textbox', {name: 'IP Addresses'})
    ).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Add Filter'})).not.toBeInTheDocument();
    expect(listMock).not.toHaveBeenCalled();
  });

  it('falls back to the data filters tab for unknown filter type segments', async () => {
    // Stale link to the tab the custom filters table used to live in
    MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      body: [CustomInboundFilterFixture({id: '1', name: 'A filter'})],
    });
    render(<ProjectFilters />, {
      organization: inboundFiltersV2Org,
      outletContext: {
        project: ProjectFixture({...project, features: ['discard-groups']}),
      },
      initialRouterConfig: {
        ...initialRouterConfig,
        location: {
          pathname: `/settings/${organization.slug}/projects/${project.slug}/filters/custom-filters/`,
        },
      },
    });

    expect(await screen.findByRole('tab', {name: 'Data Filters'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(await screen.findByText('A filter')).toBeInTheDocument();
    expect(screen.getByRole('textbox', {name: 'IP Addresses'})).toBeInTheDocument();
  });

  it('hides the legacy list fields once the table lists the lists as rows', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    expect(screen.queryByRole('textbox', {name: 'Releases'})).not.toBeInTheDocument();
    expect(
      screen.queryByRole('textbox', {name: 'Error Message'})
    ).not.toBeInTheDocument();
    // The IP list stays a project option, so its field stays.
    expect(screen.getByRole('textbox', {name: 'IP Addresses'})).toBeInTheDocument();
  });

  it('loads custom filters from the API and filters them by search', async () => {
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'Ignore flaky connection errors',
        conditions: [{type: 'error_message', value: ['*ConnectionError*']}],
      }),
      CustomInboundFilterFixture({
        id: '2',
        name: 'Drop debug log spam',
        active: false,
        conditions: [{type: 'log_message', value: ['*DEBUG*']}],
      }),
    ]);

    expect(await screen.findByText('Ignore flaky connection errors')).toBeInTheDocument();
    expect(screen.getByText('Drop debug log spam')).toBeInTheDocument();
    const table = screen.getByRole('table');
    expect(within(table).getByText('Error Message')).toBeInTheDocument();
    expect(within(table).getByText('*ConnectionError*')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('textbox', {name: 'Search filters'}));
    await userEvent.paste('ConnectionError');
    expect(screen.getByText('Ignore flaky connection errors')).toBeInTheDocument();
    expect(screen.queryByText('Drop debug log spam')).not.toBeInTheDocument();
  });

  it('shows the volume each filter dropped, and zero for a filter with no outcomes', async () => {
    const statsMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/stats_v2/`,
      body: {
        intervals: ['2024-01-01T00:00:00Z', '2024-01-02T00:00:00Z'],
        groups: [
          // One filter reports under one reason, and drops data in every category it
          // applies to. The row stacks the categories and totals them.
          {
            by: {reason: 'custom-inbound-filter:1', category: 'error'},
            series: {'sum(quantity)': [4, 6]},
          },
          {
            by: {reason: 'custom-inbound-filter:1', category: 'log_item'},
            series: {'sum(quantity)': [1, 1]},
          },
          {
            by: {reason: 'custom-inbound-filter:1', category: 'trace_metric'},
            series: {'sum(quantity)': [2, 3]},
          },
          // A reason belonging to a built-in filter must not land on a row.
          {
            by: {reason: 'react-hydration-errors', category: 'error'},
            series: {'sum(quantity)': [99, 99]},
          },
          // A row that holds a legacy list reports under the id of that list.
          {
            by: {reason: 'error-message', category: 'error'},
            series: {'sum(quantity)': [5, 7]},
          },
        ],
      },
    });

    renderInboundFilters([
      CustomInboundFilterFixture({id: '1', name: 'Has outcomes'}),
      CustomInboundFilterFixture({id: '2', name: 'Never matched'}),
      CustomInboundFilterFixture({
        id: '3',
        name: 'Error Messages',
        legacyFilter: 'error-message',
      }),
    ]);

    expect(await screen.findByText('17')).toBeInTheDocument();
    expect(screen.getByText('0')).toBeInTheDocument();
    expect(screen.getByText('12')).toBeInTheDocument();
    expect(screen.queryByText('99')).not.toBeInTheDocument();

    // The chart is a canvas, so the cell describes the trend for assistive technology.
    expect(
      screen.getByRole('img', {name: 'Filtered volume trend, peak 10'})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('img', {name: 'Filtered volume trend, peak 0'})
    ).toBeInTheDocument();

    // Byte categories report the same data a second time, in bytes, so the request
    // has to ask for the counting categories alone.
    expect(statsMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/stats_v2/`,
      expect.objectContaining({
        query: expect.objectContaining({
          outcome: 'filtered',
          category: [
            'error',
            'transaction',
            'replay',
            'profile_chunk',
            'span',
            'log_item',
            'trace_metric',
          ],
          groupBy: ['reason', 'category'],
        }),
      })
    );
  });

  describe('last editor', () => {
    const updatedByOrg = OrganizationFixture({
      ...inboundFiltersV2Org,
      features: [...inboundFiltersV2Org.features, 'inbound-filters-updated-by'],
    });

    const userEditor: CustomInboundFilterEditor = {
      type: 'user',
      id: '7',
      name: 'Jane Doe',
      email: 'jane@example.com',
      username: 'jane@example.com',
      ip_address: '',
      avatarUrl: 'https://gravatar.com/avatar/example',
      avatar: {avatarType: 'letter_avatar', avatarUuid: null, avatarUrl: null},
    };

    // The cell of a filter's row that sits under the given column header.
    function getCell(filterName: string, column: string) {
      const columnIndex = screen
        .getAllByRole('columnheader')
        .findIndex(header => header.textContent === column);
      const row = screen
        .getAllByRole('row')
        .find(candidate => within(candidate).queryByText(filterName));
      return within(row!).getAllByRole('cell')[columnIndex]!;
    }

    it('shows the avatar of the user who last edited a filter', async () => {
      renderInboundFilters(
        [CustomInboundFilterFixture({name: 'Edited by a person', updatedBy: userEditor})],
        businessProject,
        updatedByOrg
      );
      expect(await screen.findByText('Edited by a person')).toBeInTheDocument();

      const edited = getCell('Edited by a person', 'Edited');
      await userEvent.hover(within(edited).getByTitle('Jane Doe'));
      expect(await screen.findByText('Jane Doe (jane@example.com)')).toBeInTheDocument();
    });

    it('shows only the time when no editor is recorded', async () => {
      renderInboundFilters(
        [CustomInboundFilterFixture({name: 'Edited by nobody known', updatedBy: null})],
        businessProject,
        updatedByOrg
      );
      expect(await screen.findByText('Edited by nobody known')).toBeInTheDocument();

      // The fixture was created and edited at the same moment, so both cells read
      // the same time, and the edited cell holds nothing else.
      const created = getCell('Edited by nobody known', 'Created');
      const edited = getCell('Edited by nobody known', 'Edited');
      expect(edited).toHaveTextContent(created.textContent);
      expect(within(edited).queryByRole('img')).not.toBeInTheDocument();
      expect(within(edited).queryByTitle('Jane Doe')).not.toBeInTheDocument();
    });

    it('shows no editor without the flag', async () => {
      renderInboundFilters(
        [CustomInboundFilterFixture({name: 'Edited by a person', updatedBy: userEditor})],
        businessProject,
        inboundFiltersV2Org
      );
      expect(await screen.findByText('Edited by a person')).toBeInTheDocument();

      const created = getCell('Edited by a person', 'Created');
      const edited = getCell('Edited by a person', 'Edited');
      expect(edited).toHaveTextContent(created.textContent);
      expect(within(edited).queryByTitle('Jane Doe')).not.toBeInTheDocument();
    });
  });

  it('saves a list of values as alternatives of one condition', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const createMock = MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      method: 'POST',
      body: CustomInboundFilterFixture({id: '10', name: 'Block noisy messages'}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Create Custom Filter')).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Block noisy messages');
    await enterConditions('error_message:[*timeout*,*refused*]');

    MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      body: [CustomInboundFilterFixture({id: '10', name: 'Block noisy messages'})],
    });

    await userEvent.click(within(dialog).getByRole('button', {name: 'Create Filter'}));

    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        CUSTOM_INBOUND_FILTERS_URL,
        expect.objectContaining({
          method: 'POST',
          data: {
            name: 'Block noisy messages',
            dataType: 'error',
            conditions: [
              {
                type: 'error_message',
                operator: 'glob',
                value: ['*timeout*', '*refused*'],
              },
            ],
          },
        })
      )
    );
  });

  it('hides the notes field behind a button and saves the notes it holds', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const createMock = MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      method: 'POST',
      body: CustomInboundFilterFixture({id: '10', name: 'Ignore health checks'}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).queryByRole('textbox', {name: 'Notes'})
    ).not.toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Ignore health checks');
    await enterConditions('error_message:*health*');

    await userEvent.click(within(dialog).getByRole('button', {name: 'Add Note'}));
    const notes = within(dialog).getByRole('textbox', {name: 'Notes'});
    await userEvent.click(notes);
    await userEvent.paste('  See TICKET-1  ');

    await userEvent.click(within(dialog).getByRole('button', {name: 'Create Filter'}));

    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        CUSTOM_INBOUND_FILTERS_URL,
        expect.objectContaining({
          method: 'POST',
          data: expect.objectContaining({notes: 'See TICKET-1'}),
        })
      )
    );
  });

  it('shows the notes of a filter and clears them when emptied', async () => {
    renderInboundFilters([
      CustomInboundFilterFixture({id: '1', notes: 'Why this exists'}),
    ]);

    const editMock = MockApiClient.addMockResponse({
      url: `${CUSTOM_INBOUND_FILTERS_URL}1/`,
      method: 'PUT',
      body: CustomInboundFilterFixture({id: '1'}),
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Edit filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).queryByRole('button', {name: 'Add Note'})
    ).not.toBeInTheDocument();
    const notes = within(dialog).getByRole('textbox', {name: 'Notes'});
    expect(notes).toHaveValue('Why this exists');

    await userEvent.clear(notes);
    await userEvent.click(within(dialog).getByRole('button', {name: 'Save Changes'}));

    await waitFor(() =>
      expect(editMock).toHaveBeenCalledWith(
        `${CUSTOM_INBOUND_FILTERS_URL}1/`,
        expect.objectContaining({
          method: 'PUT',
          data: expect.objectContaining({notes: null}),
        })
      )
    );
  });

  it('shows the notes of a filter when hovering its name', async () => {
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'Ignore health checks',
        notes: 'Load balancer probes',
      }),
      CustomInboundFilterFixture({id: '2', name: 'No notes'}),
    ]);

    await userEvent.hover(await screen.findByText('Ignore health checks'));
    expect(await screen.findByText('Load balancer probes')).toBeInTheDocument();
  });

  it('cuts long notes in the tooltip and points at the modal', async () => {
    const lines = Array.from({length: 12}, (_, index) => `Line ${index + 1}`);
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'Ignore health checks',
        notes: lines.join('\n'),
      }),
    ]);

    await userEvent.hover(await screen.findByText('Ignore health checks'));
    expect(
      await screen.findByText('Edit the filter to read the full note.')
    ).toBeInTheDocument();
    expect(screen.getByText(/Line 10…/)).toBeInTheDocument();
    expect(screen.queryByText(/Line 11/)).not.toBeInTheDocument();
  });

  it('suggests a name once every condition of the draft has a value', async () => {
    renderInboundFilters([], businessProject, nameSuggestionOrg);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const validateMock = MockApiClient.addMockResponse({
      url: VALIDATE_URL,
      method: 'POST',
      body: {errors: {}, suggestedName: 'Ignore timeouts'},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    expect(await screen.findByText('Create Custom Filter')).toBeInTheDocument();

    // Leaving a field while a condition is still empty asks for nothing.
    await userEvent.click(screen.getByRole('textbox', {name: 'Name'}));
    await userEvent.tab();
    expect(validateMock).not.toHaveBeenCalled();

    await enterConditions('error_message:*timeout*');
    await userEvent.click(screen.getByText('Create Custom Filter'));

    await waitFor(() =>
      expect(screen.getByRole('textbox', {name: 'Name'})).toHaveValue('Ignore timeouts')
    );
    expect(validateMock).toHaveBeenCalledWith(
      VALIDATE_URL,
      expect.objectContaining({
        method: 'POST',
        data: {
          dataType: 'error',
          conditions: [{type: 'error_message', operator: 'glob', value: ['*timeout*']}],
        },
      })
    );
  });

  it('keeps a name the user typed and suggests one once they clear it', async () => {
    renderInboundFilters([], businessProject, nameSuggestionOrg);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const validateMock = MockApiClient.addMockResponse({
      url: VALIDATE_URL,
      method: 'POST',
      body: {errors: {}, suggestedName: 'Ignore timeouts'},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    expect(await screen.findByText('Create Custom Filter')).toBeInTheDocument();
    const nameField = screen.getByRole('textbox', {name: 'Name'});
    await userEvent.type(nameField, 'My own name');
    await enterConditions('error_message:*timeout*');
    await userEvent.click(screen.getByText('Create Custom Filter'));
    expect(validateMock).not.toHaveBeenCalled();
    expect(nameField).toHaveValue('My own name');

    // Clearing alone asks for nothing; leaving the empty field does.
    await userEvent.clear(nameField);
    expect(validateMock).not.toHaveBeenCalled();
    await userEvent.click(screen.getByText('Create Custom Filter'));

    await waitFor(() => expect(nameField).toHaveValue('Ignore timeouts'));
    expect(validateMock).toHaveBeenCalledTimes(1);
  });

  it('does not ask for a name suggestion without the feature', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const validateMock = MockApiClient.addMockResponse({
      url: VALIDATE_URL,
      method: 'POST',
      body: {errors: {}, suggestedName: 'Ignore timeouts'},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    expect(await screen.findByText('Create Custom Filter')).toBeInTheDocument();
    await enterConditions('error_message:*timeout*');
    await userEvent.click(screen.getByText('Create Custom Filter'));

    expect(validateMock).not.toHaveBeenCalled();
    expect(screen.getByRole('textbox', {name: 'Name'})).toHaveValue('');
  });

  it('shows the values of a condition as alternatives and edits them as one list', async () => {
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'Old releases',
        conditions: [{type: 'release', value: ['1.*', '2.*', '3.*', '4.*', '5.*']}],
      }),
    ]);

    expect(await screen.findByText('Old releases')).toBeInTheDocument();
    expect(screen.getByText('1.*')).toBeInTheDocument();
    expect(screen.getByText('3.*')).toBeInTheDocument();
    expect(screen.queryByText('4.*')).not.toBeInTheDocument();
    expect(screen.getByText('2 more')).toBeInTheDocument();
    expect(screen.getAllByText('or')).toHaveLength(3);

    // The folded values open from the keyboard, not only on hover.
    expect(screen.getByText('2 more')).toHaveAttribute('tabindex', '0');
    act(() => screen.getByText('2 more').focus());
    expect(await screen.findByText('4.*')).toBeInTheDocument();
    expect(screen.getByText('5.*')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Edit filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Edit Custom Filter')).toBeInTheDocument();
    // The patterns stay as stored, as one list under "is".
    expect(
      within(dialog).getByRole('row', {name: 'release:[1.*,2.*,3.*,4.*,5.*]'})
    ).toBeInTheDocument();
  });

  it('joins the conditions of a filter with AND', async () => {
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'One condition',
        conditions: [{type: 'release', value: ['1.*']}],
      }),
      CustomInboundFilterFixture({
        id: '2',
        name: 'Three conditions',
        conditions: [
          {type: 'release', value: ['1.*']},
          {type: 'error_message', value: ['*timeout*']},
          {type: 'error_value', value: ['*boom*']},
        ],
      }),
    ]);

    expect(await screen.findByText('Three conditions')).toBeInTheDocument();
    expect(screen.getAllByText('and')).toHaveLength(2);
  });

  it('edits the lines of a legacy list row as text', async () => {
    // A legacy list of the project settings moves into the table as one row with
    // one condition. Its lines stay a plain list, comments included, instead of a
    // query, and keep their condition and data type.
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'Error Messages',
        legacyFilter: 'error-message',
        conditions: [
          {type: 'error_message', value: ['*timeout*', '# retired', '*refused*']},
        ],
      }),
    ]);

    const editMock = MockApiClient.addMockResponse({
      url: `${CUSTOM_INBOUND_FILTERS_URL}1/`,
      method: 'PUT',
      body: CustomInboundFilterFixture({id: '1', name: 'Error Messages'}),
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Edit filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Edit Custom Filter')).toBeInTheDocument();
    expect(
      within(dialog).queryByRole('combobox', {name: 'Add a search term'})
    ).not.toBeInTheDocument();
    expect(within(dialog).getByRole('combobox', {name: 'Data Type'})).toBeDisabled();

    const lines = within(dialog).getByRole('textbox', {name: 'Error Message'});
    expect(lines).toHaveValue('*timeout*\n# retired\n*refused*');

    // Blank lines and surrounding whitespace are not patterns, as in the settings.
    await userEvent.clear(lines);
    await userEvent.paste('*timeout*\n\n  # retired  \n');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Save Changes'}));

    await waitFor(() =>
      expect(editMock).toHaveBeenCalledWith(
        `${CUSTOM_INBOUND_FILTERS_URL}1/`,
        expect.objectContaining({
          method: 'PUT',
          data: {
            name: 'Error Messages',
            dataType: 'error',
            conditions: [
              {
                type: 'error_message',
                operator: 'glob',
                value: ['*timeout*', '# retired'],
              },
            ],
          },
        })
      )
    );
  });

  it('keeps a condition type it does not know', async () => {
    // A newer deploy can store a condition type this bundle has no description
    // for. It has to stay visible in the table and in the modal, where the builder
    // flags it, instead of breaking the page.
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'Filter from a newer deploy',
        conditions: [{type: 'error_value', value: ['*boom*']}],
      }),
    ]);

    expect(await screen.findByText('Filter from a newer deploy')).toBeInTheDocument();
    expect(screen.getByText('error_value')).toBeInTheDocument();
    expect(screen.getByText('*boom*')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Edit filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Edit Custom Filter')).toBeInTheDocument();
    expect(within(dialog).getByRole('row', {name: /error_value:.*boom/})).toHaveAttribute(
      'aria-invalid',
      'true'
    );
  });

  it('shows an error when the filters fail to load', async () => {
    MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      statusCode: 500,
      body: {detail: 'Internal Error'},
    });

    render(<ProjectFilters />, {
      organization: inboundFiltersV2Org,
      outletContext: {project},
      initialRouterConfig,
    });

    expect(await screen.findByRole('button', {name: 'Retry'})).toBeInTheDocument();
  });

  it('toggles a filter active state via the API', async () => {
    renderInboundFilters([
      CustomInboundFilterFixture({id: '1', name: 'Active filter', active: true}),
    ]);

    const toggleMock = MockApiClient.addMockResponse({
      url: `${CUSTOM_INBOUND_FILTERS_URL}1/`,
      method: 'PUT',
      body: CustomInboundFilterFixture({id: '1', name: 'Active filter', active: false}),
    });

    await userEvent.click(await screen.findByRole('checkbox', {name: 'Disable filter'}));

    await waitFor(() =>
      expect(toggleMock).toHaveBeenCalledWith(
        `${CUSTOM_INBOUND_FILTERS_URL}1/`,
        expect.objectContaining({method: 'PUT', data: {active: false}})
      )
    );
  });

  it('creates a filter via the modal', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const createMock = MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      method: 'POST',
      body: CustomInboundFilterFixture({id: '10', name: 'Block spam messages'}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Create Custom Filter')).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Block spam messages');
    await enterConditions('error_message:spam');

    // Override the list response so the post-create refetch shows the new filter
    MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      body: [CustomInboundFilterFixture({id: '10', name: 'Block spam messages'})],
    });

    await userEvent.click(within(dialog).getByRole('button', {name: 'Create Filter'}));

    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        CUSTOM_INBOUND_FILTERS_URL,
        expect.objectContaining({
          method: 'POST',
          data: {
            name: 'Block spam messages',
            dataType: 'error',
            conditions: [{type: 'error_message', operator: 'equals', value: ['spam']}],
          },
        })
      )
    );
    expect(await screen.findByText('Block spam messages')).toBeInTheDocument();
  });

  it('creates a filter with an error type and an error message condition', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const createMock = MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      method: 'POST',
      body: CustomInboundFilterFixture({id: '10', name: 'Undefined type errors'}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Create Custom Filter')).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Undefined type errors');
    await enterConditions('error_message:*undefined* error_type:TypeError');

    await userEvent.click(within(dialog).getByRole('button', {name: 'Create Filter'}));

    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        CUSTOM_INBOUND_FILTERS_URL,
        expect.objectContaining({
          method: 'POST',
          data: {
            name: 'Undefined type errors',
            dataType: 'error',
            conditions: [
              {type: 'error_message', operator: 'glob', value: ['*undefined*']},
              {type: 'error_type', operator: 'equals', value: ['TypeError']},
            ],
          },
        })
      )
    );
  });

  it('keeps the modal open when creating a filter fails', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const createMock = MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      method: 'POST',
      statusCode: 400,
      body: {detail: 'Log message filters are not enabled for this organization.'},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Bad filter');
    await enterConditions('error_message:x');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Create Filter'}));

    await waitFor(() => expect(createMock).toHaveBeenCalled());
    expect(
      await screen.findByText(
        'Log message filters are not enabled for this organization.'
      )
    ).toBeInTheDocument();
    // The modal stays open so the user can correct the error
    expect(within(dialog).getByText('Create Custom Filter')).toBeInTheDocument();
  });

  it('shows the field errors the API returns for a condition value', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const createMock = MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      method: 'POST',
      statusCode: 400,
      // The DRF shape: one entry per condition, messages under the field name.
      body: {conditions: [{}, {value: ['10.0.0.* is not an IP address or CIDR range.']}]},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Block the office');
    await enterConditions('error_message:x');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Create Filter'}));

    await waitFor(() => expect(createMock).toHaveBeenCalled());
    expect(
      await screen.findAllByText('10.0.0.* is not an IP address or CIDR range.')
    ).not.toHaveLength(0);
    expect(within(dialog).getByText('Create Custom Filter')).toBeInTheDocument();
  });

  it('edits a filter via the modal', async () => {
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'Original name',
        conditions: [{type: 'error_message', value: ['*Error*']}],
      }),
    ]);

    const editMock = MockApiClient.addMockResponse({
      url: `${CUSTOM_INBOUND_FILTERS_URL}1/`,
      method: 'PUT',
      body: CustomInboundFilterFixture({id: '1', name: 'Updated name'}),
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Edit filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Edit Custom Filter')).toBeInTheDocument();

    await userEvent.clear(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Updated name');

    MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      body: [CustomInboundFilterFixture({id: '1', name: 'Updated name'})],
    });

    await userEvent.click(within(dialog).getByRole('button', {name: 'Save Changes'}));

    await waitFor(() =>
      expect(editMock).toHaveBeenCalledWith(
        `${CUSTOM_INBOUND_FILTERS_URL}1/`,
        expect.objectContaining({
          method: 'PUT',
          data: {
            name: 'Updated name',
            dataType: 'error',
            conditions: [{type: 'error_message', operator: 'glob', value: ['*Error*']}],
          },
        })
      )
    );
    expect(await screen.findByText('Updated name')).toBeInTheDocument();
  });

  it('keeps an IP address condition when the data type changes', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await enterConditions('ip_address:10.0.0.0/8');

    // Every data type carries the client IP, so the condition stays valid after
    // the switch, the way a release condition does.
    await userEvent.click(within(dialog).getByRole('combobox', {name: 'Data Type'}));
    await userEvent.click(within(dialog).getByRole('option', {name: 'Spans'}));
    expect(
      within(dialog).getByRole('row', {name: 'ip_address:10.0.0.0/8'})
    ).toHaveAttribute('aria-invalid', 'false');
  });

  it('negates an IP address condition as does not match', async () => {
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'Outside the office',
        conditions: [{type: 'ip_address', operator: 'not_cidr', value: ['10.0.0.0/8']}],
      }),
    ]);

    expect(await screen.findByText('Outside the office')).toBeInTheDocument();
    expect(screen.getByText('does not match')).toBeInTheDocument();

    const editMock = MockApiClient.addMockResponse({
      url: `${CUSTOM_INBOUND_FILTERS_URL}1/`,
      method: 'PUT',
      body: CustomInboundFilterFixture({id: '1', name: 'Outside the office'}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Edit filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByRole('row', {name: '!ip_address:10.0.0.0/8'})
    ).toBeInTheDocument();
    // The address field matches a range or does not; "is" would read as text.
    const operatorButton = within(dialog).getByRole('button', {
      name: 'Edit operator for filter: ip_address',
    });
    expect(operatorButton).toHaveTextContent('does not match');
    await userEvent.click(operatorButton);
    expect(await screen.findByRole('option', {name: 'matches'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'is not'})).not.toBeInTheDocument();
    // Escape would close the modal, so the menu closes on a pick.
    await userEvent.click(screen.getByRole('option', {name: 'does not match'}));

    // The value dropdown says what the field takes.
    await userEvent.click(
      within(dialog).getByRole('button', {name: 'Edit value for filter: ip_address'})
    );
    expect(
      await screen.findByText(
        'An IP address or a CIDR range, e.g. 203.0.113.7 or 10.0.0.0/8'
      )
    ).toBeInTheDocument();
    // Escape would close the modal, so Enter commits the value as it is.
    await userEvent.keyboard('{Enter}');

    await userEvent.click(within(dialog).getByRole('button', {name: 'Save Changes'}));

    await waitFor(() =>
      expect(editMock).toHaveBeenCalledWith(
        `${CUSTOM_INBOUND_FILTERS_URL}1/`,
        expect.objectContaining({
          method: 'PUT',
          data: {
            name: 'Outside the office',
            dataType: 'error',
            conditions: [
              {type: 'ip_address', operator: 'not_cidr', value: ['10.0.0.0/8']},
            ],
          },
        })
      )
    );
  });

  it('offers the version comparisons first on release', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Old releases');
    await enterConditions('release:1.0');

    await userEvent.click(
      within(dialog).getByRole('button', {name: 'Edit operator for filter: release'})
    );
    const names = screen.getAllByRole('option').map(option => option.textContent);
    expect(names.slice(0, 5)).toEqual(['is', '>=', '<=', '>', '<']);
    // The API has no "is not" for text, so the menu only offers the other negations.
    expect(names).not.toContain('is not');
    expect(names).toContain('does not contain');
    await userEvent.click(screen.getByRole('option', {name: '<'}));
    expect(within(dialog).getByRole('row', {name: 'release:<1.0'})).toBeInTheDocument();

    await userEvent.click(
      within(dialog).getByRole('button', {name: 'Edit value for filter: release'})
    );
    expect(await screen.findByText('A version, e.g. 1.2.0')).toBeInTheDocument();
  });

  it('keeps a gated data type selectable when editing', async () => {
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'Drop debug log spam',
        dataType: 'log',
        conditions: [{type: 'log_message', value: ['*DEBUG*']}],
      }),
    ]);

    await userEvent.click(await screen.findByRole('button', {name: 'Edit filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Edit Custom Filter')).toBeInTheDocument();

    // The stored data type stays selectable even though the org lacks the logs
    // ingestion feature.
    expect(within(dialog).getByText('Logs')).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('combobox', {name: 'Data Type'}));
    expect(within(dialog).getByRole('option', {name: 'Logs'})).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('option', {name: 'Logs'}));

    await userEvent.click(
      within(dialog).getAllByRole('combobox', {name: 'Add a search term'}).at(-1)!
    );
    expect(await screen.findByRole('option', {name: 'log_message'})).toBeInTheDocument();
  });

  it('deletes a filter', async () => {
    renderInboundFilters([CustomInboundFilterFixture({id: '1', name: 'Delete me'})]);

    const deleteMock = MockApiClient.addMockResponse({
      url: `${CUSTOM_INBOUND_FILTERS_URL}1/`,
      method: 'DELETE',
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Delete filter'}));

    // Override the list response so the post-delete refetch drops the filter
    MockApiClient.addMockResponse({url: CUSTOM_INBOUND_FILTERS_URL, body: []});

    await userEvent.click(await screen.findByRole('button', {name: 'Confirm'}));

    await waitFor(() =>
      expect(deleteMock).toHaveBeenCalledWith(
        `${CUSTOM_INBOUND_FILTERS_URL}1/`,
        expect.objectContaining({method: 'DELETE'})
      )
    );
    await waitFor(() => expect(screen.queryByText('Delete me')).not.toBeInTheDocument());
  });

  it('gates log and metric data types behind ingestion features', async () => {
    renderInboundFilters([]);

    await userEvent.click(await screen.findByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('combobox', {name: 'Data Type'}));

    expect(within(dialog).getByRole('option', {name: 'Errors'})).toBeInTheDocument();
    // The catch-all needs no ingestion feature: it filters whichever data types
    // the organization does ingest.
    expect(
      within(dialog).getByRole('option', {name: 'All Data Types'})
    ).toBeInTheDocument();
    expect(within(dialog).queryByRole('option', {name: 'Logs'})).not.toBeInTheDocument();
    expect(
      within(dialog).queryByRole('option', {name: 'Metrics'})
    ).not.toBeInTheDocument();
  });

  it('offers log and metric data types when the ingestion features are enabled', async () => {
    MockApiClient.addMockResponse({url: CUSTOM_INBOUND_FILTERS_URL, body: []});
    render(<ProjectFiltersWithModal />, {
      organization: OrganizationFixture({
        ...organization,
        features: [
          'inbound-filters-v2',
          'inbound-filters-v2-ui',
          'ourlogs-ingestion',
          'tracemetrics-ingestion',
        ],
      }),
      outletContext: {project: businessProject},
      initialRouterConfig,
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('combobox', {name: 'Data Type'}));

    expect(within(dialog).getByRole('option', {name: 'Logs'})).toBeInTheDocument();
    expect(within(dialog).getByRole('option', {name: 'Metrics'})).toBeInTheDocument();
  });

  it('only offers condition properties for the selected data type', async () => {
    MockApiClient.addMockResponse({url: CUSTOM_INBOUND_FILTERS_URL, body: []});
    render(<ProjectFiltersWithModal />, {
      organization: OrganizationFixture({
        ...organization,
        features: [
          'inbound-filters-v2',
          'inbound-filters-v2-ui',
          'ourlogs-ingestion',
          'tracemetrics-ingestion',
        ],
      }),
      outletContext: {project: businessProject},
      initialRouterConfig,
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    // Data type defaults to Errors, so even with all ingestion features
    // enabled the key menu only offers error properties.
    await userEvent.click(
      within(dialog).getAllByRole('combobox', {name: 'Add a search term'}).at(-1)!
    );

    expect(
      await screen.findByRole('option', {name: 'error_message'})
    ).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'error_type'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'geo_country_code'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'release'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'environment'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'ip_address'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'metric_name'})).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'log_message'})).not.toBeInTheDocument();
  });

  it('round-trips operators between the table, the query, and the API', async () => {
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'Old or odd releases',
        conditions: [
          {type: 'release', operator: 'does_not_start_with', value: ['2.', '3.']},
          {type: 'release', operator: 'lt', value: ['2.0.0']},
          {type: 'error_message', operator: 'contains', value: ['timeout']},
          {type: 'geo_country_code', operator: 'equals', value: ['US']},
          // Stored before operators existed: a raw glob pattern.
          {type: 'error_type', value: ['*Error']},
        ],
      }),
    ]);

    expect(await screen.findByText('Old or odd releases')).toBeInTheDocument();
    // A negated list reads with "and": the release must match none of them. The
    // other four join the five conditions.
    expect(screen.getByText('does not start with')).toBeInTheDocument();
    expect(screen.getAllByText('and')).toHaveLength(5);
    expect(screen.getByText('<')).toBeInTheDocument();
    expect(screen.getByText('contains')).toBeInTheDocument();
    expect(screen.getByText('is')).toBeInTheDocument();
    expect(screen.getByText('*Error')).toBeInTheDocument();

    const editMock = MockApiClient.addMockResponse({
      url: `${CUSTOM_INBOUND_FILTERS_URL}1/`,
      method: 'PUT',
      body: CustomInboundFilterFixture({id: '1', name: 'Old or odd releases'}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Edit filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Edit Custom Filter')).toBeInTheDocument();
    const [negatedOperator] = within(dialog).getAllByRole('button', {
      name: 'Edit operator for filter: release',
    });
    expect(negatedOperator).toHaveTextContent('does not start with');
    expect(
      within(dialog).getByRole('row', {name: /^!release:.*\[2\.,3\.\]$/})
    ).toBeInTheDocument();
    expect(within(dialog).getByRole('row', {name: 'release:<2.0.0'})).toBeInTheDocument();
    expect(
      within(dialog).getByRole('button', {
        name: 'Edit operator for filter: error_message',
      })
    ).toHaveTextContent('contains');
    expect(
      within(dialog).getByRole('row', {name: 'geo_country_code:US'})
    ).toBeInTheDocument();
    // A raw glob stays a glob: its star keeps its meaning under "is".
    expect(
      within(dialog).getByRole('row', {name: 'error_type:*Error'})
    ).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole('button', {name: 'Save Changes'}));

    await waitFor(() =>
      expect(editMock).toHaveBeenCalledWith(
        `${CUSTOM_INBOUND_FILTERS_URL}1/`,
        expect.objectContaining({
          method: 'PUT',
          data: {
            name: 'Old or odd releases',
            dataType: 'error',
            conditions: [
              {type: 'release', operator: 'does_not_start_with', value: ['2.', '3.']},
              {type: 'release', operator: 'lt', value: ['2.0.0']},
              {type: 'error_message', operator: 'contains', value: ['timeout']},
              {type: 'geo_country_code', operator: 'equals', value: ['US']},
              {type: 'error_type', operator: 'glob', value: ['*Error']},
            ],
          },
        })
      )
    );
  });

  it('refuses "is not" and tells which operators negate', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();
    const createMock = MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      method: 'POST',
      body: CustomInboundFilterFixture({id: '10', name: 'Not spam'}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Not spam');
    await enterConditions('!error_message:spam');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Create Filter'}));

    expect(
      await within(dialog).findByText(/error_message does not take "is not"/)
    ).toBeInTheDocument();
    expect(createMock).not.toHaveBeenCalled();
  });

  it('warns in the modal when an error condition targets an obfuscated platform', async () => {
    const warningLink = {name: 'Learn how to match the incoming error.'};
    renderInboundFilters(
      [],
      ProjectFixture({...businessProject, platform: 'javascript-react'})
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Create Custom Filter')).toBeInTheDocument();
    expect(within(dialog).queryByRole('link', warningLink)).not.toBeInTheDocument();

    await enterConditions('error_type:TypeError');
    expect(within(dialog).getByRole('link', warningLink)).toBeInTheDocument();

    await userEvent.click(
      within(dialog).getByRole('button', {name: 'Remove filter: error_type'})
    );
    await enterConditions('release:1.0');
    expect(within(dialog).queryByRole('link', warningLink)).not.toBeInTheDocument();
  });

  it('does not warn in the modal on a backend platform', async () => {
    renderInboundFilters([], ProjectFixture({...businessProject, platform: 'python'}));

    await userEvent.click(await screen.findByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Create Custom Filter')).toBeInTheDocument();
    expect(
      within(dialog).queryByRole('link', {name: 'Learn how to match the incoming error.'})
    ).not.toBeInTheDocument();
  });

  it('creates a catch-all filter for a browser version range', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const createMock = MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      method: 'POST',
      body: CustomInboundFilterFixture({id: '10', name: 'Chrome 120 to 122'}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Chrome 120 to 122');
    await userEvent.click(within(dialog).getByRole('combobox', {name: 'Data Type'}));
    await userEvent.click(within(dialog).getByRole('option', {name: 'All Data Types'}));

    // Every data type carries the browser, so the catch-all offers both conditions.
    await userEvent.click(
      within(dialog).getAllByRole('combobox', {name: 'Add a search term'}).at(-1)!
    );
    expect(await screen.findByRole('option', {name: 'browser_name'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'browser_version'})).toBeInTheDocument();

    await userEvent.paste(
      'browser_name:Chrome browser_version:>=120 browser_version:<123'
    );
    await userEvent.click(within(dialog).getByRole('button', {name: 'Create Filter'}));

    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        CUSTOM_INBOUND_FILTERS_URL,
        expect.objectContaining({
          method: 'POST',
          data: {
            name: 'Chrome 120 to 122',
            dataType: 'all',
            conditions: [
              {type: 'browser_name', operator: 'equals', value: ['Chrome']},
              {type: 'browser_version', operator: 'gte', value: ['120']},
              {type: 'browser_version', operator: 'lt', value: ['123']},
            ],
          },
        })
      )
    );
  });

  it('offers the version comparisons on browser version', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await enterConditions('browser_version:120');

    await userEvent.click(
      within(dialog).getByRole('button', {
        name: 'Edit operator for filter: browser_version',
      })
    );
    const names = screen.getAllByRole('option').map(option => option.textContent);
    expect(names.slice(0, 5)).toEqual(['is', '>=', '<=', '>', '<']);
    await userEvent.click(screen.getByRole('option', {name: '<'}));

    await userEvent.click(
      within(dialog).getByRole('button', {name: 'Edit value for filter: browser_version'})
    );
    expect(await screen.findByText('A version, e.g. 1.2.0')).toBeInTheDocument();
  });

  it('sends a browser name with a wildcard as a glob', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const createMock = MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      method: 'POST',
      body: CustomInboundFilterFixture({id: '10', name: 'Old Chrome and Safari'}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Old Chrome and Safari');
    await enterConditions('browser_name:[Chrome*,*Safari] browser_version:<110');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Create Filter'}));

    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        CUSTOM_INBOUND_FILTERS_URL,
        expect.objectContaining({
          method: 'POST',
          data: {
            name: 'Old Chrome and Safari',
            dataType: 'error',
            conditions: [
              {type: 'browser_name', operator: 'glob', value: ['Chrome*', '*Safari']},
              {type: 'browser_version', operator: 'lt', value: ['110']},
            ],
          },
        })
      )
    );
  });

  it('refuses a comparison on the browser name', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await enterConditions('browser_name:Chrome');
    await userEvent.click(
      within(dialog).getByRole('button', {name: 'Edit operator for filter: browser_name'})
    );
    const names = screen.getAllByRole('option').map(option => option.textContent);
    expect(names).not.toContain('<');
    expect(names).toContain('starts with');
  });

  it('creates a catch-all filter that applies to every data type', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const createMock = MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      method: 'POST',
      body: CustomInboundFilterFixture({id: '10', name: 'Bad release'}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Create Custom Filter')).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Bad release');

    await userEvent.click(within(dialog).getByRole('combobox', {name: 'Data Type'}));
    await userEvent.click(within(dialog).getByRole('option', {name: 'All Data Types'}));

    // The catch-all can only match a field every data type carries, so the
    // key menu narrows to those and the note says why.
    expect(
      within(dialog).getByText(/Applies to every data type Sentry ingests/)
    ).toBeInTheDocument();
    await userEvent.click(
      within(dialog).getAllByRole('combobox', {name: 'Add a search term'}).at(-1)!
    );
    expect(await screen.findByRole('option', {name: 'release'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'environment'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'ip_address'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'error_message'})).not.toBeInTheDocument();
    expect(
      screen.queryByRole('option', {name: 'geo_country_code'})
    ).not.toBeInTheDocument();

    await userEvent.paste('release:1.2.*');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Create Filter'}));

    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        CUSTOM_INBOUND_FILTERS_URL,
        expect.objectContaining({
          method: 'POST',
          data: {
            name: 'Bad release',
            dataType: 'all',
            conditions: [{type: 'release', operator: 'glob', value: ['1.2.*']}],
          },
        })
      )
    );
  });

  it('says what an error filter and a span filter apply to', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText(/It does not apply to transactions, replays or profiles/)
    ).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole('combobox', {name: 'Data Type'}));
    await userEvent.click(within(dialog).getByRole('option', {name: 'Spans'}));
    expect(
      within(dialog).getByText('Applies to spans and transactions.')
    ).toBeInTheDocument();
  });

  it('creates a replay filter', async () => {
    renderInboundFilters([]);
    expect(await screen.findByText('No custom inbound filters yet')).toBeInTheDocument();

    const createMock = MockApiClient.addMockResponse({
      url: CUSTOM_INBOUND_FILTERS_URL,
      method: 'POST',
      body: CustomInboundFilterFixture({id: '10', name: 'Bad release'}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('textbox', {name: 'Name'}));
    await userEvent.paste('Bad release');

    await userEvent.click(within(dialog).getByRole('combobox', {name: 'Data Type'}));
    await userEvent.click(within(dialog).getByRole('option', {name: 'Replays'}));

    // A replay has no field of its own to match, only the ones every data type carries.
    await userEvent.click(
      within(dialog).getAllByRole('combobox', {name: 'Add a search term'}).at(-1)!
    );
    expect(await screen.findByRole('option', {name: 'release'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'error_message'})).not.toBeInTheDocument();

    await userEvent.paste('release:1.2.*');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Create Filter'}));

    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        CUSTOM_INBOUND_FILTERS_URL,
        expect.objectContaining({
          method: 'POST',
          data: {
            name: 'Bad release',
            dataType: 'replay',
            conditions: [{type: 'release', operator: 'glob', value: ['1.2.*']}],
          },
        })
      )
    );
  });

  it('shows the data type of every filter in the table', async () => {
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'Errors only',
        dataType: 'error',
        conditions: [{type: 'release', value: ['1.*']}],
      }),
      CustomInboundFilterFixture({
        id: '2',
        name: 'Every data type',
        dataType: 'all',
        conditions: [{type: 'release', value: ['1.*']}],
      }),
    ]);

    const table = await screen.findByRole('table');
    expect(within(table).getByText('Errors')).toBeInTheDocument();
    expect(within(table).getByText('All')).toBeInTheDocument();
  });

  it('derives the data type from the conditions when the API omits it', async () => {
    renderInboundFilters([
      CustomInboundFilterFixture({
        id: '1',
        name: 'Log filter',
        dataType: undefined,
        conditions: [{type: 'log_message', value: ['*DEBUG*']}],
      }),
      CustomInboundFilterFixture({
        id: '2',
        name: 'Release filter',
        dataType: undefined,
        conditions: [{type: 'release', value: ['1.*']}],
      }),
    ]);

    expect(await screen.findByText('Logs')).toBeInTheDocument();
    expect(screen.getByText('Errors')).toBeInTheDocument();
  });

  it('flags conditions the new data type does not offer', async () => {
    MockApiClient.addMockResponse({url: CUSTOM_INBOUND_FILTERS_URL, body: []});
    render(<ProjectFiltersWithModal />, {
      organization: OrganizationFixture({
        ...organization,
        features: [
          'inbound-filters-v2',
          'inbound-filters-v2-ui',
          'ourlogs-ingestion',
          'tracemetrics-ingestion',
        ],
      }),
      outletContext: {project: businessProject},
      initialRouterConfig,
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Add Filter'}));
    const dialog = await screen.findByRole('dialog');
    await enterConditions('error_message:boom');
    expect(within(dialog).getByRole('row', {name: 'error_message:boom'})).toHaveAttribute(
      'aria-invalid',
      'false'
    );

    await userEvent.click(within(dialog).getByRole('combobox', {name: 'Data Type'}));
    await userEvent.click(within(dialog).getByRole('option', {name: 'Metrics'}));

    // Metrics carry no error message, so the condition stays for the user to fix
    // and blocks the save until then.
    expect(within(dialog).getByRole('row', {name: 'error_message:boom'})).toHaveAttribute(
      'aria-invalid',
      'true'
    );
  });

  const readOnlyOrg = OrganizationFixture({
    ...organization,
    access: [],
    features: ['inbound-filters-v2', 'inbound-filters-v2-ui'],
  });

  it('disables custom filter controls without project:write access', async () => {
    renderInboundFilters(
      [CustomInboundFilterFixture({id: '1', name: 'A filter'})],
      businessProject,
      readOnlyOrg
    );

    expect(await screen.findByRole('checkbox', {name: 'Disable filter'})).toBeDisabled();
    expect(screen.getByRole('button', {name: 'Add Filter'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    // The row offers to view the filter in place of editing it.
    expect(screen.queryByRole('button', {name: 'Edit filter'})).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'View filter'})).toBeEnabled();

    const deleteButton = screen.getByRole('button', {name: 'Delete filter'});
    expect(deleteButton).toHaveAttribute('aria-disabled', 'true');
    await userEvent.hover(deleteButton);
    expect(
      await screen.findByText('You need project write access to edit filters.')
    ).toBeInTheDocument();
  });

  it('shows every condition of a filter read only without project:write access', async () => {
    renderInboundFilters(
      [
        CustomInboundFilterFixture({
          id: '1',
          name: 'Old releases',
          conditions: [{type: 'release', value: ['1.*', '2.*', '3.*', '4.*', '5.*']}],
        }),
      ],
      businessProject,
      readOnlyOrg
    );

    await userEvent.click(await screen.findByRole('button', {name: 'View filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('View Custom Filter')).toBeInTheDocument();
    expect(
      within(dialog).getByText('Sentry drops data that meets every condition below.')
    ).toBeInTheDocument();
    expect(within(dialog).getByRole('textbox', {name: 'Name'})).toBeDisabled();
    expect(within(dialog).getByRole('combobox', {name: 'Data Type'})).toBeDisabled();
    expect(
      within(dialog).getByRole('row', {name: 'release:[1.*,2.*,3.*,4.*,5.*]'})
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText('You need project write access to edit filters.')
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByRole('button', {name: 'Save Changes'})
    ).not.toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole('button', {name: 'Close'}));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('shows the lines of a legacy list row read only without project:write access', async () => {
    renderInboundFilters(
      [
        CustomInboundFilterFixture({
          id: '1',
          name: 'Error Messages',
          legacyFilter: 'error-message',
          conditions: [{type: 'error_message', value: ['*timeout*', '*refused*']}],
        }),
      ],
      ProjectFixture({...businessProject, platform: 'javascript-react'}),
      readOnlyOrg
    );

    await userEvent.click(await screen.findByRole('button', {name: 'View filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText(
        'Sentry drops data whose Error Message matches any pattern below, one per line.'
      )
    ).toBeInTheDocument();

    // Read only rather than disabled, so the patterns can still be copied.
    const lines = within(dialog).getByRole('textbox', {name: 'Error Message'});
    expect(lines).toHaveValue('*timeout*\n*refused*');
    expect(lines).toHaveAttribute('readonly');
    expect(lines).toBeEnabled();

    // The warning explains why a pattern may miss what an issue shows.
    expect(
      within(dialog).getByRole('link', {name: 'Learn how to match the incoming error.'})
    ).toBeInTheDocument();
  });

  it('points at viewing the filter for the values a tooltip leaves out', async () => {
    const values = Array.from({length: 15}, (_, index) => `${index}.*`);
    renderInboundFilters(
      [CustomInboundFilterFixture({conditions: [{type: 'release', value: values}]})],
      businessProject,
      readOnlyOrg
    );

    const more = await screen.findByText('12 more');
    act(() => more.focus());
    expect(
      await screen.findByText('Showing 10 of 12. View the filter to see every value.')
    ).toBeInTheDocument();
  });

  it('points at editing the filter for the values a tooltip leaves out', async () => {
    const values = Array.from({length: 15}, (_, index) => `${index}.*`);
    renderInboundFilters([
      CustomInboundFilterFixture({conditions: [{type: 'release', value: values}]}),
    ]);

    const more = await screen.findByText('12 more');
    act(() => more.focus());
    expect(
      await screen.findByText('Showing 10 of 12. Edit the filter to see every value.')
    ).toBeInTheDocument();
  });

  it('lists filters as not applied when the plan lacks custom inbound filters', async () => {
    renderInboundFilters(
      [CustomInboundFilterFixture({id: '1', name: 'A filter'})],
      project
    );

    expect(await screen.findByText('A filter')).toBeInTheDocument();
    expect(
      screen.getByText(/Saved filters are kept but not applied/)
    ).toBeInTheDocument();
    expect(screen.getByRole('checkbox', {name: 'Disable filter'})).toBeDisabled();
    expect(screen.getByRole('button', {name: 'Add Filter'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByRole('button', {name: 'Delete filter'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );

    // The filters still open read only, so the organization sees what they hold.
    await userEvent.click(screen.getByRole('button', {name: 'View filter'}));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('View Custom Filter')).toBeInTheDocument();
    expect(
      within(dialog).getByText('Your plan does not include custom inbound filters.')
    ).toBeInTheDocument();
  });

  it('disables configuration for non project:write users', async () => {
    render(<ProjectFilters />, {
      organization: OrganizationFixture({access: []}),
      outletContext: {project},
      initialRouterConfig,
    });

    const checkboxes = await screen.findAllByRole('checkbox');
    checkboxes.forEach(checkbox => {
      expect(checkbox).toBeDisabled();
    });

    expect(screen.queryByRole('button', {name: 'Save'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Cancel'})).not.toBeInTheDocument();
  });

  it('shows disclaimer if error message filter is populated', async () => {
    render(<ProjectFilters />, {
      organization,
      outletContext: {
        project: {
          ...project,
          features: ['custom-inbound-filters'],
          options: {'filters:error_messages': 'test'},
        },
      },
      initialRouterConfig,
    });

    expect(
      await screen.findByText(
        "Minidumps, obfuscated or minified exceptions (ProGuard, errors in the minified production build of React), and Internet Explorer's i18n errors cannot be filtered by message."
      )
    ).toBeInTheDocument();
  });

  it('disables undiscard tombstone for users without project:write', async () => {
    const discardProject = ProjectFixture({...project, features: ['discard-groups']});
    const discardOrg = OrganizationFixture({access: [], features: ['discard-groups']});

    render(<ProjectFilters />, {
      organization: discardOrg,
      outletContext: {project: discardProject},
      initialRouterConfig: {
        ...initialRouterConfig,
        location: {
          pathname: `/settings/${discardOrg.slug}/projects/${discardProject.slug}/filters/discarded-groups/`,
        },
      },
    });

    expect(await screen.findByRole('button', {name: 'Undiscard'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });
});
