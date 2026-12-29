import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {DisplayType, WidgetType} from 'sentry/views/dashboards/types';
import {WidgetBuilderProvider} from 'sentry/views/dashboards/widgetBuilder/contexts/widgetBuilderContext';

import {WidgetBuilderDatasetSelector as DatasetSelector} from './datasetSelector';

describe('DatasetSelector', () => {
  it('changes the dataset', async () => {
    const {router} = render(
      <WidgetBuilderProvider>
        <DatasetSelector />
      </WidgetBuilderProvider>
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Errors'}));

    await userEvent.click(await screen.findByRole('option', {name: 'Issues'}));

    await waitFor(() => {
      expect(router.location.query).toEqual(expect.objectContaining({dataset: 'issue'}));
    });
  });

  it('restores a Trace Metrics table when switching back to the dataset', async () => {
    const {router} = render(<DatasetSelector />, {
      organization: OrganizationFixture({features: ['tracemetrics-enabled']}),
      additionalWrapper: WidgetBuilderProvider,
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/dashboard/1/',
          query: {
            dataset: WidgetType.TRACEMETRICS,
            displayType: DisplayType.TABLE,
            field: ['sum(value,alpha_metric,counter,none)'],
          },
        },
      },
    });

    await userEvent.click(
      await screen.findByRole('button', {name: 'Application Metrics'})
    );
    await userEvent.click(await screen.findByRole('option', {name: 'Errors'}));

    await userEvent.click(await screen.findByRole('button', {name: 'Errors'}));
    await userEvent.click(
      await screen.findByRole('option', {name: 'Application Metrics'})
    );

    await waitFor(() => {
      expect(router.location.query).toEqual(
        expect.objectContaining({
          dataset: WidgetType.TRACEMETRICS,
          displayType: DisplayType.TABLE,
        })
      );
    });
  });

  it('does not show the transactions dataset', async () => {
    render(
      <WidgetBuilderProvider>
        <DatasetSelector />
      </WidgetBuilderProvider>
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Errors'}));
    expect(await screen.findByRole('option', {name: 'Issues'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Transactions'})).not.toBeInTheDocument();
  });
});
