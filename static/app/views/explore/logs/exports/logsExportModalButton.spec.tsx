import {LogFixture} from 'sentry-fixture/log';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {OurLogKnownFieldKey} from 'sentry/views/explore/logs/types';

import {LogsExportModalButton, type LogsQueryInfo} from './logsExportModalButton';

const mockTrackAnalytics = jest.fn();

jest.mock('sentry/utils/analytics', () => ({
  trackAnalytics: (...args: unknown[]) => mockTrackAnalytics(...args),
}));

describe('LogsExportModalButton', () => {
  const organization = OrganizationFixture({features: ['discover-query']});

  const tableData = [
    LogFixture({
      id: 'log-1',
      [OurLogKnownFieldKey.PROJECT_ID]: '1',
      [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
    }),
  ];

  const queryInfo: LogsQueryInfo = {
    dataset: 'logs',
    field: ['message'],
    project: [1],
    query: '',
    sampling: 'HIGHEST_ACCURACY',
    sort: ['-timestamp'],
  };

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
  });

  async function renderAndOpen() {
    render(
      <LogsExportModalButton
        error={null}
        estimatedRowCount={100}
        isLoading={false}
        queryInfo={queryInfo}
        supportsAllColumns
        supportsLocalDownload={false}
        tableData={tableData}
        title="Logs Export"
      />,
      {organization}
    );
    renderGlobalModal();
    const exportButton = screen.getByRole('button', {name: 'Export'});
    await userEvent.click(exportButton);
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    return exportButton;
  }

  it('opens the export modal and tracks open analytics', async () => {
    await renderAndOpen();

    expect(mockTrackAnalytics).toHaveBeenCalledWith(
      'logs.export_modal',
      expect.objectContaining({action: 'open'})
    );
  });

  it('tracks cancel analytics with escape_key when closed via Escape', async () => {
    const exportButton = await renderAndOpen();
    // The pointer is still over Export, so its tooltip would take the first
    // Escape. In a browser the modal's focus trap blurs Export, which closes it.
    await userEvent.unhover(exportButton);

    await userEvent.keyboard('{Escape}');

    await waitFor(() => {
      expect(mockTrackAnalytics).toHaveBeenCalledWith(
        'logs.export_modal',
        expect.objectContaining({action: 'cancel', close_reason: 'escape_key'})
      );
    });
  });

  it('does not double-fire cancel analytics when closed via the Cancel button', async () => {
    await renderAndOpen();

    await userEvent.click(await screen.findByRole('button', {name: 'Cancel'}));

    // The Cancel button itself fires cancel/cancel_button. The onClose
    // callback receives no reason in the programmatic-close path and must
    // skip its own cancel event so we don't get a duplicate.
    await waitFor(() => {
      expect(mockTrackAnalytics).toHaveBeenCalledWith(
        'logs.export_modal',
        expect.objectContaining({action: 'cancel', close_reason: 'cancel_button'})
      );
    });
    const cancelCalls = mockTrackAnalytics.mock.calls.filter(
      ([event, payload]) => event === 'logs.export_modal' && payload?.action === 'cancel'
    );
    expect(cancelCalls).toHaveLength(1);
  });
});
