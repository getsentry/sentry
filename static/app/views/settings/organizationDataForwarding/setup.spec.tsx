import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {DataForwarderProviderSlug, type DataForwarder} from './util/types';
import OrganizationDataForwardingSetup from './setup';

const organization = OrganizationFixture({features: ['data-forwarding']});

function dataForwarder(provider: DataForwarderProviderSlug): DataForwarder {
  return {
    id: provider,
    provider,
    config: {},
    enrollNewProjects: false,
    enrolledProjects: [],
    isEnabled: true,
    organizationId: organization.id,
    projectConfigs: [],
  };
}

describe('OrganizationDataForwardingSetup', () => {
  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      body: [],
    });
  });

  it.each([
    {
      scenario: 'all providers available',
      providers: [],
      tab: 'Splunk',
      field: 'Instance URL',
    },
    {
      scenario: 'only Splunk available',
      providers: [DataForwarderProviderSlug.SEGMENT, DataForwarderProviderSlug.SQS],
      tab: 'Splunk',
      field: 'Instance URL',
    },
    {
      scenario: 'Splunk already configured',
      providers: [DataForwarderProviderSlug.SPLUNK],
      tab: 'Segment',
      field: 'Write Key',
    },
    {
      scenario: 'only SQS available',
      providers: [DataForwarderProviderSlug.SPLUNK, DataForwarderProviderSlug.SEGMENT],
      tab: 'Amazon SQS',
      field: 'Queue URL',
    },
  ])(
    'shows the first available form on load with $scenario',
    async ({providers, tab, field}) => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/forwarding/`,
        body: providers.map(dataForwarder),
      });
      render(<OrganizationDataForwardingSetup />, {organization});

      await waitFor(() => {
        const disabledTabs = screen
          .getAllByRole('tab')
          .filter(providerTab => providerTab.getAttribute('aria-disabled') === 'true');
        expect(disabledTabs).toHaveLength(providers.length);
      });
      expect(await screen.findByRole('tab', {name: tab})).toHaveAttribute(
        'aria-selected',
        'true'
      );
      expect(await screen.findByRole('textbox', {name: field})).toBeEnabled();
    }
  );
  it('waits for existing forwarders before showing a form', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/forwarding/`,
      body: [dataForwarder(DataForwarderProviderSlug.SPLUNK)],
    });
    render(<OrganizationDataForwardingSetup />, {organization});

    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();

    expect(await screen.findByRole('textbox', {name: 'Write Key'})).toBeEnabled();
    expect(screen.queryByTestId('loading-indicator')).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox', {name: 'Instance URL'})).not.toBeInTheDocument();
  });

  it('switches forms when selecting another provider', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/forwarding/`,
      body: [],
    });
    render(<OrganizationDataForwardingSetup />, {organization});

    expect(await screen.findByRole('textbox', {name: 'Instance URL'})).toBeEnabled();
    await userEvent.click(screen.getByRole('tab', {name: 'Segment'}));
    expect(await screen.findByRole('textbox', {name: 'Write Key'})).toBeEnabled();
    expect(screen.queryByRole('textbox', {name: 'Instance URL'})).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', {name: 'Amazon SQS'}));
    expect(await screen.findByRole('textbox', {name: 'Queue URL'})).toBeEnabled();
    await userEvent.click(screen.getByRole('tab', {name: 'Splunk'}));
    expect(await screen.findByRole('textbox', {name: 'Instance URL'})).toBeEnabled();
  });

  it('falls back when a provider selected during loading is already configured', async () => {
    const forwarders = Promise.withResolvers<DataForwarder[]>();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/forwarding/`,
      body: () => forwarders.promise,
    });
    render(<OrganizationDataForwardingSetup />, {organization});

    await userEvent.click(screen.getByRole('tab', {name: 'Segment'}));
    await userEvent.click(screen.getByRole('tab', {name: 'Splunk'}));
    forwarders.resolve([dataForwarder(DataForwarderProviderSlug.SPLUNK)]);

    expect(await screen.findByRole('textbox', {name: 'Write Key'})).toBeEnabled();
    expect(screen.getByRole('tab', {name: 'Segment'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(screen.getByRole('tab', {name: 'Splunk'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.queryByRole('textbox', {name: 'Instance URL'})).not.toBeInTheDocument();
  });

  it('shows an error without a form and retries loading existing forwarders', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/forwarding/`,
      statusCode: 500,
    });
    render(<OrganizationDataForwardingSetup />, {organization});

    expect(await screen.findByText('Failed to load data forwarders')).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/forwarding/`,
      body: [dataForwarder(DataForwarderProviderSlug.SPLUNK)],
    });
    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));

    expect(await screen.findByRole('textbox', {name: 'Write Key'})).toBeEnabled();
    expect(screen.queryByText('Failed to load data forwarders')).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox', {name: 'Instance URL'})).not.toBeInTheDocument();
  });

  it('shows a warning without a form when all providers are configured', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/forwarding/`,
      body: Object.values(DataForwarderProviderSlug).map(dataForwarder),
    });
    render(<OrganizationDataForwardingSetup />, {organization});

    expect(
      await screen.findByText(
        'Cannot create any more forwarders, manage your existing ones instead.'
      )
    ).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    for (const tab of screen.getAllByRole('tab')) {
      expect(tab).toHaveAttribute('aria-disabled', 'true');
    }
  });
});
