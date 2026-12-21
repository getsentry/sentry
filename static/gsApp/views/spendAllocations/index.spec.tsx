import {ProjectFixture} from 'getsentry-test/fixtures/project';
import {
  mockRootAllocations,
  mockSpendAllocations,
} from 'getsentry-test/fixtures/spendAllocation';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {initializeOrg} from 'sentry-test/initializeOrg';
import {
  act,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {toast} from '@sentry/scraps/toast';

import {ProjectsStore} from 'sentry/stores/projectsStore';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import {SpendAllocationsRoot} from 'getsentry/views/spendAllocations/index';

function getAllocationRows() {
  const table = screen.getByRole('table', {name: 'Project allocations'});
  const rowGroups = within(table).getAllByRole('rowgroup');
  return within(rowGroups[1]!).getAllByRole('row');
}

describe('SpendAllocations feature enable flow', () => {
  let organization: any, subscription: any, mockGet: any, dateTs: number;
  beforeEach(() => {
    organization = initializeOrg({
      organization: {features: ['spend-allocations']},
    }).organization;
    subscription = SubscriptionFixture({organization, plan: 'am1_f'});
    MockApiClient.clearMockResponses();
    dateTs = Math.max(
      Date.now() / 1000,
      new Date(subscription.onDemandPeriodStart + 'T00:00:00.000').getTime() / 1000
    );
    mockGet = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'GET',
      body: [],
      status: 403,
      statusCode: 403,
      match: [MockApiClient.matchQuery({timestamp: dateTs})],
    });
  });

  it('renders enable button for owners/billing in an org that has not enabled spend allocations', async () => {
    organization.access = [
      'org:read',
      'org:write',
      'org:admin',
      'org:billing',
      'project:read',
      'project:admin',
    ];
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    await waitFor(() => screen.findByRole('button', {name: 'Get started'}));

    const enableSpendAllocations = screen.getByRole('button', {name: 'Get started'});
    expect(enableSpendAllocations).toBeInTheDocument();
    expect(enableSpendAllocations).toBeEnabled();
  });

  it('does not render for YY partnership', async () => {
    subscription = SubscriptionFixture({
      plan: 'am2_business',
      partner: {
        externalId: 'x123x',
        name: 'YY Org',
        partnership: {id: 'YY', displayName: 'YY', supportNote: 'foo'},
        isActive: true,
      },
      organization,
    });
    SubscriptionStore.set(organization.slug, subscription);
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    expect(await screen.findByTestId('partnership-note')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Get Started'})).not.toBeInTheDocument();
  });

  it('does not render enable button for non billing role for org that has not enabled spend allocations', async () => {
    organization.access = ['project:read', 'project:admin'];
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    // Waiting a tick for requests to finish
    await act(tick);
    expect(screen.queryByRole('button', {name: 'Get Started'})).not.toBeInTheDocument();
  });

  it('re-fetches org and project spend-allocations on enable click', async () => {
    organization.access = [
      'org:read',
      'org:write',
      'org:admin',
      'org:billing',
      'project:read',
      'project:admin',
    ];
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    const enableSpendAllocations = await screen.findByRole('button', {
      name: 'Get started',
    });
    expect(mockGet).toHaveBeenCalledTimes(1);

    MockApiClient.clearMockResponses();
    const toggleRequestMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/toggle/`,
      method: 'POST',
    });
    const createAllocationsRequestMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/index/`,
      method: 'POST',
    });
    const mockGet_success = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'GET',
      body: [],
      status: 200,
      statusCode: 200,
      match: [MockApiClient.matchQuery({timestamp: dateTs})],
    });

    await userEvent.click(enableSpendAllocations);
    expect(toggleRequestMock).toHaveBeenCalled();
    expect(createAllocationsRequestMock).toHaveBeenCalled();
    expect(mockGet_success).toHaveBeenCalledTimes(2);
  });
});

describe('enabled Spend Allocations page', () => {
  let organization: any, subscription: any, dateTs: any;
  beforeEach(() => {
    organization = initializeOrg({
      organization: {features: ['spend-allocations']},
    }).organization;
    organization.access = [
      'org:read',
      'org:write',
      'org:admin',
      'org:billing',
      'project:read',
      'project:admin',
    ];
    subscription = SubscriptionFixture({organization, plan: 'am1_f'});
    MockApiClient.clearMockResponses();
    dateTs = Math.max(
      Date.now() / 1000,
      new Date(subscription.onDemandPeriodStart + 'T00:00:00.000').getTime() / 1000
    );
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'GET',
      body: mockSpendAllocations,
      status: 200,
      statusCode: 200,
      match: [MockApiClient.matchQuery({timestamp: dateTs})],
    });
  });

  it('Does not render with insufficient access', async () => {
    organization.access = ['org:read'];
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    // Waiting a tick for requests to finish
    await act(tick);
    expect(screen.queryByTestId('spend-allocation-form')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Category Errors'})
    ).not.toBeInTheDocument();
  });

  it('renders allocations table', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    expect(
      await screen.findByRole('table', {name: 'Project allocations'})
    ).toBeInTheDocument();
  });

  it('renders billing metric select dropdown', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    expect(
      await screen.findByRole('button', {name: 'Category Errors'})
    ).toBeInTheDocument();
  });

  it('properly filters allocations by select dropdown', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});

    const dropdown = await screen.findByRole('button', {name: 'Category Errors'});
    await selectEvent.select(dropdown, 'Transactions');
    expect(
      await screen.findByRole('button', {name: 'Category Transactions'})
    ).toBeInTheDocument();
    await screen.findByText('Un-Allocated Transactions Pool');
    await screen.findByRole('table', {name: 'Project allocations'});
    const tableRows = getAllocationRows();
    expect(tableRows).toHaveLength(1); // org allocations are no longer included in table rows

    await selectEvent.select(dropdown, 'Attachments');
    expect(
      await screen.findByRole('button', {name: 'Category Attachments'})
    ).toBeInTheDocument();
    await screen.findByText('Un-Allocated Attachments Pool');
    expect(screen.getByText('No allocations set')).toBeInTheDocument();

    await selectEvent.openMenu(dropdown);
    // assert dropdown options are properly rendered
    // This is hacky. the CompactSelect component sets the option value as the test-id
    expect(screen.getByTestId('errors')).toBeInTheDocument();
    expect(screen.getByTestId('transactions')).toBeInTheDocument();
    expect(screen.getByTestId('attachments')).toBeInTheDocument();
  });

  it('only renders allocation-supported categories that are on the subscription', async () => {
    const am3Sub = SubscriptionFixture({organization, plan: 'am3_f'});
    render(<SpendAllocationsRoot subscription={am3Sub} />, {organization});

    const dropdown = await screen.findByRole('button', {name: 'Category Errors'});
    await selectEvent.openMenu(dropdown);
    expect(screen.getByTestId('errors')).toBeInTheDocument();
    expect(screen.queryByTestId('transactions')).not.toBeInTheDocument();
    expect(screen.getByTestId('attachments')).toBeInTheDocument();
  });

  // NOTE: Period navigation has been removed for now
  // eslint-disable-next-line jest/no-disabled-tests
  it.skip('refetches allocations on view period change', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    await screen.findByRole('table', {name: 'Project allocations'});
    const tableRows = getAllocationRows();
    expect(tableRows).toHaveLength(2); // default metric is error with 2 project mocks

    const date = new Date(dateTs * 1000);
    date.setMonth(date.getMonth() + 1);
    const start = new Date(subscription.onDemandPeriodEnd + 'T00:00:00.000');
    start.setDate(start.getDate() + 1);
    const nextTs = Math.max(date.getTime() / 1000, new Date(start).getTime() / 1000);

    const mockGet_success = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'GET',
      body: mockRootAllocations,
      status: 200,
      statusCode: 200,
      match: [MockApiClient.matchQuery({timestamp: nextTs})],
    });
    await userEvent.click(screen.getByTestId('nextPeriod'));
    expect(await screen.findByText('No allocations set')).toBeInTheDocument();
    expect(mockGet_success).toHaveBeenCalledTimes(1);
  });

  it('deletes allocations on disable', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    await screen.findByRole('table', {name: 'Project allocations'});
    expect(
      screen.queryByRole('button', {name: 'Create Organization-Level Allocation'})
    ).not.toBeInTheDocument();

    MockApiClient.clearMockResponses();
    const mockDelete = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/index/`,
      method: 'DELETE',
    });
    const mockGet = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'GET',
      body: [],
      status: 200,
      statusCode: 200,
      match: [MockApiClient.matchQuery({timestamp: dateTs})],
    });

    await userEvent.click(
      screen.getByRole('button', {name: 'Disable Spend Allocations'})
    );
    renderGlobalModal();
    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
    expect(mockDelete).toHaveBeenCalledTimes(1);
    expect(mockGet).toHaveBeenCalledTimes(2);
  });
});

describe('enabled Spend Allocations page without root', () => {
  let organization: any, subscription: any, dateTs: any, mockGet: any;
  beforeEach(() => {
    organization = initializeOrg({
      organization: {features: ['spend-allocations']},
    }).organization;
    organization.access = [
      'org:read',
      'org:write',
      'org:admin',
      'org:billing',
      'project:read',
      'project:admin',
    ];
    subscription = SubscriptionFixture({organization, plan: 'am1_f'});
    MockApiClient.clearMockResponses();
    dateTs = Math.max(
      Date.now() / 1000,
      new Date(subscription.onDemandPeriodStart + 'T00:00:00.000').getTime() / 1000
    );
    mockGet = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'GET',
      body: [],
      status: 200,
      statusCode: 200,
      match: [MockApiClient.matchQuery({timestamp: dateTs})],
    });
  });

  it('renders missing root card', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    expect(mockGet).toHaveBeenCalledTimes(1);
    await screen.findByTestId('missing-root');
  });

  it('creates root allocation for billing metric', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});

    await screen.findByRole('button', {name: 'Create Organization-Level Allocation'});
    expect(mockGet).toHaveBeenCalledTimes(2);
    const enableSpendAllocation = screen.getByRole('button', {
      name: 'Create Organization-Level Allocation',
    });

    MockApiClient.clearMockResponses();
    const requestMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'POST',
    });
    const mockGet_success = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'GET',
      body: mockRootAllocations,
      status: 200,
      statusCode: 200,
      match: [MockApiClient.matchQuery({timestamp: dateTs})],
    });

    await userEvent.click(enableSpendAllocation);
    expect(requestMock).toHaveBeenCalled();
    expect(mockGet_success).toHaveBeenCalledTimes(2);
  });

  it('shows a fallback error when the create request fails without a response body', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});

    const enableSpendAllocation = await screen.findByRole('button', {
      name: 'Create Organization-Level Allocation',
    });

    const requestMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'POST',
      statusCode: 500,
      body: undefined,
    });

    await userEvent.click(enableSpendAllocation);
    expect(requestMock).toHaveBeenCalled();
    expect(
      await screen.findByText('Unable to create spend allocation. Please try again.')
    ).toBeInTheDocument();
  });
});

describe('POST Create spend allocation', () => {
  let organization: any, subscription: any, projects: any, mockPost: any, dateTs: number;
  beforeEach(() => {
    projects = [
      ProjectFixture({
        id: String(mockSpendAllocations[3]!.targetId),
        slug: mockSpendAllocations[3]!.targetSlug,
      }),
      ProjectFixture({
        id: String(mockSpendAllocations[4]!.targetId),
        slug: mockSpendAllocations[4]!.targetSlug,
      }),
      ProjectFixture({
        // transaction allocation
        id: String(mockSpendAllocations[5]!.targetId),
        slug: mockSpendAllocations[5]!.targetSlug,
      }),
    ];
    organization = initializeOrg({
      organization: {features: ['spend-allocations']},
    }).organization;
    subscription = SubscriptionFixture({organization, plan: 'am1_f'});
    MockApiClient.clearMockResponses();
    dateTs = Math.max(
      Date.now() / 1000,
      new Date(subscription.onDemandPeriodStart + 'T00:00:00.000').getTime() / 1000
    );
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'GET',
      body: mockSpendAllocations,
      status: 200,
      statusCode: 200,
      match: [MockApiClient.matchQuery({timestamp: dateTs})],
    });
    mockPost = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'POST',
      status: 200,
      statusCode: 200,
    });
    ProjectsStore.loadInitialData(projects);
  });

  it('opens and closes form', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    expect(
      await screen.findByRole('button', {name: 'New Allocation'})
    ).toBeInTheDocument();

    await userEvent.click(screen.getByText('New Allocation'));
    const {waitForModalToHide} = renderGlobalModal();
    expect(await screen.findByRole('button', {name: 'Cancel'})).toBeInTheDocument();
    expect(screen.getByTestId('spend-allocation-form')).toBeInTheDocument();

    await userEvent.click(screen.getByText('Cancel'));
    await waitForModalToHide();

    expect(
      await screen.findByRole('button', {name: 'New Allocation'})
    ).toBeInTheDocument();
    expect(screen.queryByTestId('spend-allocation-form')).not.toBeInTheDocument();
  });

  it('creates an allocation without period timestamps', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    await screen.findByText('Un-Allocated Errors Pool');
    await userEvent.click(screen.getByRole('button', {name: 'New Allocation'}));
    renderGlobalModal();

    await screen.findByTestId('spend-allocation-form');
    await selectEvent.select(
      screen.getByText('Select a project to continue'),
      'Projfoo-transaction'
    );
    await userEvent.clear(screen.getByTestId('allocation-input'));
    await userEvent.type(screen.getByTestId('allocation-input'), '35');
    await userEvent.click(screen.getByTestId('spend-allocation-submit'));

    expect(mockPost).toHaveBeenCalledTimes(1);
    expect(mockPost.mock.calls[0][1].data).toEqual({
      billing_metric: 'error',
      target_id: '3',
      target_type: 'Project',
      desired_quantity: '35',
    });
  });

  it('switches the allocation between volume and spend', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    await screen.findByText('Un-Allocated Errors Pool');
    await userEvent.click(screen.getByRole('button', {name: 'New Allocation'}));
    renderGlobalModal();

    const modal = await screen.findByRole('dialog', {name: /^Allocate Errors by/});
    expect(within(modal).getByText('Allocate Errors by Volume')).toBeInTheDocument();
    expect(within(modal).getByText('Allocation Amount:')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('checkbox', {name: 'Allocate via Spend'}));

    expect(within(modal).getByText('Allocate Errors by Spend')).toBeInTheDocument();
    expect(within(modal).getByText('Allocation Spend:')).toBeInTheDocument();
    expect(within(modal).getByText('Available Unallocated Spend')).toBeInTheDocument();
  });

  it('creates an allocation for the selected category', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    await screen.findByText('Un-Allocated Errors Pool');
    await userEvent.click(screen.getByRole('button', {name: 'New Allocation'}));
    renderGlobalModal();

    const modal = await screen.findByRole('dialog', {name: /^Allocate Errors by/});
    await selectEvent.select(
      within(modal).getByRole('combobox', {name: 'Category'}),
      'Transactions'
    );
    await selectEvent.select(
      within(modal).getByText('Select a project to continue'),
      'Projfoo-E1'
    );
    await userEvent.clear(screen.getByTestId('allocation-input'));
    await userEvent.type(screen.getByTestId('allocation-input'), '20');
    await userEvent.click(within(modal).getByRole('button', {name: 'Submit'}));

    expect(mockPost).toHaveBeenCalledTimes(1);
    expect(mockPost.mock.calls[0][1].data).toEqual({
      billing_metric: 'transaction',
      target_id: '1',
      target_type: 'Project',
      desired_quantity: '20',
    });
  });

  it('filters target project list', async () => {
    // TODO: figure out how to write tests for SelectField component.
  });

  it('prevents submit on incomplete form', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    expect(
      await screen.findByRole('button', {name: 'New Allocation'})
    ).toBeInTheDocument();
    await userEvent.click(screen.getByText('New Allocation'));
    renderGlobalModal();

    await userEvent.click(screen.getByText('Submit'));

    expect(mockPost.mock.calls).toHaveLength(0);
  });
});

describe('Disable Submit button in Spend Allocation', () => {
  let organization: any, subscription: any, projects: any, dateTs: number;
  beforeEach(() => {
    projects = [
      ProjectFixture({
        id: String(mockSpendAllocations[3]!.targetId),
        slug: mockSpendAllocations[3]!.targetSlug,
      }),
      ProjectFixture({
        id: String(mockSpendAllocations[4]!.targetId),
        slug: mockSpendAllocations[4]!.targetSlug,
      }),
      ProjectFixture({
        // transaction allocation
        id: String(mockSpendAllocations[5]!.targetId),
        slug: mockSpendAllocations[5]!.targetSlug,
      }),
    ];
    organization = initializeOrg({
      organization: {features: ['spend-allocations']},
    }).organization;
    subscription = SubscriptionFixture({organization, plan: 'am1_f'});
    MockApiClient.clearMockResponses();
    dateTs = Math.max(
      Date.now() / 1000,
      new Date(subscription.onDemandPeriodStart + 'T00:00:00.000').getTime() / 1000
    );
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'GET',
      body: [],
      status: 200,
      statusCode: 200,
      match: [MockApiClient.matchQuery({timestamp: dateTs})],
    });
    ProjectsStore.loadInitialData(projects);
  });

  it('prevents submit with no root allocations', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    expect(
      await screen.findByRole('button', {name: 'New Allocation'})
    ).toBeInTheDocument();
    await userEvent.click(screen.getByText('New Allocation'));
    renderGlobalModal();

    await userEvent.click(screen.getByText('Select a project to continue'));
    expect(screen.getByText(projects[0].slug)).toBeInTheDocument();
    await userEvent.click(screen.getByText(projects[0].slug));

    expect(screen.getByTestId('spend-allocation-submit')).toBeDisabled();
  });

  it('disables the spend toggle without a cost per item', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    await userEvent.click(await screen.findByRole('button', {name: 'New Allocation'}));
    renderGlobalModal();

    await screen.findByRole('dialog');
    expect(screen.getByRole('checkbox', {name: 'Allocate via Spend'})).toBeDisabled();
  });
});

describe('DELETE spend allocation', () => {
  let organization: any, subscription: any, mockDelete: any, mockGet: any, dateTs: number;
  beforeEach(() => {
    organization = initializeOrg({
      organization: {features: ['spend-allocations']},
    }).organization;
    subscription = SubscriptionFixture({organization, plan: 'am1_f'});
    MockApiClient.clearMockResponses();
    dateTs = Math.max(
      Date.now() / 1000,
      new Date(subscription.onDemandPeriodStart + 'T00:00:00.000').getTime() / 1000
    );
    mockGet = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'GET',
      body: mockSpendAllocations,
      status: 200,
      statusCode: 200,
      match: [MockApiClient.matchQuery({timestamp: dateTs})],
    });
    mockDelete = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'DELETE',
      status: 200,
      statusCode: 200,
      match: [
        MockApiClient.matchQuery({
          billing_metric: 'error',
          target_id: 1,
          target_type: 'Project',
        }),
      ],
    });
  });
  it('renders delete button for project allocations', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    await screen.findByRole('table', {name: 'Project allocations'});
    const tableRows = getAllocationRows();
    expect(tableRows).toHaveLength(2);
    expect(
      within(tableRows[0]!).getByRole('button', {name: 'Delete'})
    ).toBeInTheDocument();
    expect(
      within(tableRows[1]!).getByRole('button', {name: 'Delete'})
    ).toBeInTheDocument();
  });
  it('fires delete request on click', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    expect(mockGet.mock.calls).toHaveLength(1);
    await screen.findByRole('table', {name: 'Project allocations'});
    const tableRows = getAllocationRows();
    await userEvent.click(within(tableRows[0]!).getByRole('button', {name: 'Delete'}));

    expect(mockDelete.mock.calls).toHaveLength(1);
    expect(mockDelete.mock.calls[0][1].query).toEqual({
      billing_metric: 'error',
      target_id: 1,
      target_type: 'Project',
    });
    // Assert that it refetches allocations on success
    expect(mockGet.mock.calls).toHaveLength(4);
  });
});

describe('PUT edit spend allocation', () => {
  let organization: any, subscription: any, projects: any, mockPut: any, dateTs: number;
  beforeEach(() => {
    projects = [
      ProjectFixture({
        id: String(mockSpendAllocations[2]!.targetId),
        slug: mockSpendAllocations[2]!.targetSlug,
      }),
      ProjectFixture({
        id: String(mockSpendAllocations[3]!.targetId),
        slug: mockSpendAllocations[3]!.targetSlug,
      }),
      ProjectFixture({
        // transaction allocation
        id: String(mockSpendAllocations[4]!.targetId),
        slug: mockSpendAllocations[4]!.targetSlug,
      }),
    ];
    organization = initializeOrg({
      organization: {features: ['spend-allocations']},
    }).organization;
    subscription = SubscriptionFixture({organization, plan: 'am1_f'});
    MockApiClient.clearMockResponses();
    dateTs = Math.max(
      Date.now() / 1000,
      new Date(subscription.onDemandPeriodStart + 'T00:00:00.000').getTime() / 1000
    );
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'GET',
      body: mockSpendAllocations,
      status: 200,
      statusCode: 200,
      match: [MockApiClient.matchQuery({timestamp: dateTs})],
    });
    mockPut = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'PUT',
      status: 200,
      statusCode: 200,
    });
    ProjectsStore.loadInitialData(projects);
  });

  it('opens, initializes form on edit, and submits PUT', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    await screen.findByRole('table', {name: 'Project allocations'});
    const tableRows = getAllocationRows();
    expect(tableRows).toHaveLength(2);
    expect(within(tableRows[0]!).getByRole('button', {name: 'Edit'})).toBeInTheDocument();

    // Should be editing the first 'error' allocation (mockSpendAllocations[2])
    await userEvent.click(within(tableRows[0]!).getByRole('button', {name: 'Edit'}));
    renderGlobalModal();

    expect(await screen.findByRole('button', {name: 'Cancel'})).toBeInTheDocument();
    expect(screen.getByTestId('spend-allocation-form')).toBeInTheDocument();

    // Mock currently only includes a single project NOT allocated for errors
    expect(screen.queryAllByTestId('badge-display-name')).toHaveLength(1);

    expect(screen.getByTestId('allocation-input')).toHaveValue(
      mockSpendAllocations[2]!.reservedQuantity
    );

    await userEvent.click(screen.getByRole('checkbox', {name: 'Allocate via Spend'}));

    expect(screen.getByTestId('allocation-input')).toHaveValue(
      (mockSpendAllocations[2]!.reservedQuantity * mockSpendAllocations[2]!.costPerItem) /
        100
    );

    await userEvent.click(screen.getByText('Save Changes'));

    expect(mockPut.mock.calls).toHaveLength(1);
  });

  it('edits an allocation without period timestamps', async () => {
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    await screen.findByRole('table', {name: 'Project allocations'});

    await userEvent.click(
      within(getAllocationRows()[1]!).getByRole('button', {name: 'Edit'})
    );
    renderGlobalModal();
    await screen.findByTestId('spend-allocation-form');
    expect(screen.getByTestId('allocation-input')).toHaveValue(50);

    await userEvent.clear(screen.getByTestId('allocation-input'));
    await userEvent.type(screen.getByTestId('allocation-input'), '80');
    await userEvent.click(screen.getByText('Save Changes'));

    expect(mockPut).toHaveBeenCalledTimes(1);
    expect(mockPut.mock.calls[0][1].data).toEqual({
      billing_metric: 'error',
      target_id: '2',
      target_type: 'Project',
      desired_quantity: '80',
    });
  });

  it('shows a fallback error when the save request fails without a response body', async () => {
    jest.spyOn(toast, 'error');
    const failedPut = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'PUT',
      statusCode: 500,
      body: undefined,
    });
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    await screen.findByRole('table', {name: 'Project allocations'});

    await userEvent.click(
      within(getAllocationRows()[0]!).getByRole('button', {name: 'Edit'})
    );
    renderGlobalModal();
    await screen.findByTestId('spend-allocation-form');
    await userEvent.click(screen.getByText('Save Changes'));

    expect(failedPut).toHaveBeenCalledTimes(1);
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        'Unable to save spend allocation. Please try again.'
      )
    );
    // The form stays open so the allocation can be saved again.
    expect(screen.getByTestId('spend-allocation-form')).toBeInTheDocument();
  });

  it('shows the server error detail when the save request is rejected', async () => {
    jest.spyOn(toast, 'error');
    const detail =
      'The quantity specified is greater than the amount available. Contact sales@sentry.io to increase your limit.';
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/spend-allocations/`,
      method: 'PUT',
      statusCode: 409,
      body: {detail},
    });
    render(<SpendAllocationsRoot subscription={subscription} />, {organization});
    await screen.findByRole('table', {name: 'Project allocations'});

    await userEvent.click(
      within(getAllocationRows()[0]!).getByRole('button', {name: 'Edit'})
    );
    renderGlobalModal();
    await screen.findByTestId('spend-allocation-form');
    await userEvent.click(screen.getByText('Save Changes'));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(detail));
  });
});
