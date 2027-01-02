import fetchMock from 'jest-fetch-mock';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {ProjectsStore} from 'sentry/stores/projectsStore';

import {ProfileChunkAttachmentsButton} from './profileChunkAttachmentsButton';

const PROFILER_ID = 'abfecec9b81a401fa26705dc595814ba';

function makeAttachment(overrides = {}) {
  return {
    id: '1',
    profilerId: PROFILER_ID,
    chunkId: '11111111111111111111111111111111',
    name: 'trace.perfetto',
    contentType: 'application/x-perfetto-trace',
    dateAdded: '2024-01-02T03:04:05Z',
    ...overrides,
  };
}

describe('ProfileChunkAttachmentsButton', () => {
  const {organization, project} = initializeOrg({
    organization: {orgRole: 'member', attachmentsRole: 'member'},
  });

  const attachmentsUrl = `/organizations/${organization.slug}/profiling/chunk-attachments/`;

  const routerConfig = {
    location: {
      pathname: `/profiling/${project.slug}/`,
      query: {
        profilerId: PROFILER_ID,
        start: '2024-01-02T03:00:00Z',
        end: '2024-01-02T04:00:00Z',
      },
    },
    route: '/profiling/:projectId/',
  };

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ProjectsStore.loadInitialData([project]);
  });

  it('renders nothing when there are no attachments', async () => {
    const request = MockApiClient.addMockResponse({url: attachmentsUrl, body: []});

    const {container} = render(<ProfileChunkAttachmentsButton />, {
      organization,
      initialRouterConfig: routerConfig,
    });

    await waitFor(() => expect(request).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it('downloads a single attachment from the dropdown', async () => {
    MockApiClient.addMockResponse({url: attachmentsUrl, body: [makeAttachment()]});

    render(<ProfileChunkAttachmentsButton />, {
      organization,
      initialRouterConfig: routerConfig,
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Attachments'}));

    expect(await screen.findByRole('menuitemradio', {name: 'Download'})).toHaveAttribute(
      'href',
      `/api/0/projects/${organization.slug}/${project.slug}/profiling/chunks/${PROFILER_ID}/11111111111111111111111111111111/attachments/1/?download=1`
    );
  });

  it('groups the actions of each attachment under its chunk and name', async () => {
    MockApiClient.addMockResponse({
      url: attachmentsUrl,
      body: [
        makeAttachment({id: '1', name: 'system.perfetto'}),
        makeAttachment({
          id: '2',
          name: 'thread.json',
          chunkId: '22222222222222222222222222222222',
          contentType: 'application/json',
        }),
      ],
    });

    render(<ProfileChunkAttachmentsButton />, {
      organization,
      initialRouterConfig: routerConfig,
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Attachments'}));

    const perfettoGroup = await screen.findByRole('group', {
      name: 'Perfetto Trace: 11111111 / system.perfetto',
    });
    expect(
      within(perfettoGroup).getByRole('menuitemradio', {name: 'Open in Perfetto'})
    ).toBeInTheDocument();
    expect(
      within(perfettoGroup).getByRole('menuitemradio', {name: 'Download'})
    ).toHaveAttribute('href', expect.stringContaining('/attachments/1/?download=1'));

    const otherGroup = screen.getByRole('group', {
      name: 'Attachment: 22222222 / thread.json',
    });
    expect(
      within(otherGroup).getByRole('menuitemradio', {name: 'Download'})
    ).toHaveAttribute('href', expect.stringContaining('/attachments/2/?download=1'));
    expect(
      within(otherGroup).queryByRole('menuitemradio', {name: 'Open in Perfetto'})
    ).not.toBeInTheDocument();
  });

  describe('Open in Perfetto', () => {
    const downloadUrl = `/api/0/projects/${organization.slug}/${project.slug}/profiling/chunks/${PROFILER_ID}/11111111111111111111111111111111/attachments/1/?download=1`;
    const failedMessage =
      'Could not open the trace in Perfetto. Try again or download the file.';

    beforeEach(() => {
      MockApiClient.addMockResponse({url: attachmentsUrl, body: [makeAttachment()]});
    });

    afterEach(() => {
      fetchMock.resetMocks();
      jest.restoreAllMocks();
    });

    it('sends the trace to Perfetto', async () => {
      const perfettoWindow = {closed: false, close: jest.fn(), postMessage: jest.fn()};
      perfettoWindow.postMessage.mockImplementation(data => {
        if (data === 'PING') {
          const event = new MessageEvent('message', {
            data: 'PONG',
            origin: 'https://ui.perfetto.dev',
          });
          Object.defineProperty(event, 'source', {value: perfettoWindow});
          window.dispatchEvent(event);
        }
      });
      jest.spyOn(window, 'open').mockReturnValue(perfettoWindow as unknown as Window);
      fetchMock.route(downloadUrl, 'trace');

      render(<ProfileChunkAttachmentsButton />, {
        organization,
        initialRouterConfig: routerConfig,
      });
      await userEvent.click(await screen.findByRole('button', {name: 'Attachments'}));
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Open in Perfetto'})
      );

      await waitFor(() =>
        expect(perfettoWindow.postMessage).toHaveBeenCalledWith(
          {
            perfetto: expect.objectContaining({
              fileName: 'trace.perfetto',
              title: 'trace.perfetto',
            }),
          },
          'https://ui.perfetto.dev',
          expect.anything()
        )
      );
      expect(perfettoWindow.close).not.toHaveBeenCalled();
    });

    it('opens Perfetto and shows an error when the download fails', async () => {
      const perfettoWindow = {closed: false, close: jest.fn(), postMessage: jest.fn()};
      const openSpy = jest
        .spyOn(window, 'open')
        .mockReturnValue(perfettoWindow as unknown as Window);
      fetchMock.route(downloadUrl, '', {status: 404});

      render(<ProfileChunkAttachmentsButton />, {
        organization,
        initialRouterConfig: routerConfig,
      });
      await userEvent.click(await screen.findByRole('button', {name: 'Attachments'}));
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Open in Perfetto'})
      );

      expect(await screen.findByText(failedMessage)).toBeInTheDocument();
      expect(openSpy).toHaveBeenCalledWith('https://ui.perfetto.dev', '_blank');
      expect(fetchMock).toHaveBeenCalledWith(downloadUrl, expect.anything());
      expect(perfettoWindow.close).toHaveBeenCalled();
    });

    it('shows an error when the browser blocks the tab', async () => {
      jest.spyOn(window, 'open').mockReturnValue(null);

      render(<ProfileChunkAttachmentsButton />, {
        organization,
        initialRouterConfig: routerConfig,
      });
      await userEvent.click(await screen.findByRole('button', {name: 'Attachments'}));
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Open in Perfetto'})
      );

      expect(
        await screen.findByText(
          'Your browser blocked the Perfetto tab. Allow popups for Sentry and try again.'
        )
      ).toBeInTheDocument();
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it('shows no error when the user closes the tab', async () => {
      const errorSpy = jest.spyOn(toast, 'error');
      const perfettoWindow = {closed: true, close: jest.fn(), postMessage: jest.fn()};
      jest.spyOn(window, 'open').mockReturnValue(perfettoWindow as unknown as Window);
      let signal: AbortSignal | null | undefined;
      fetchMock.mockImplementation((_url, init) => {
        signal = init?.signal;
        return new Promise(() => {});
      });

      render(<ProfileChunkAttachmentsButton />, {
        organization,
        initialRouterConfig: routerConfig,
      });
      await userEvent.click(await screen.findByRole('button', {name: 'Attachments'}));
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Open in Perfetto'})
      );

      await waitFor(() => expect(signal?.aborted).toBe(true));
      expect(errorSpy).not.toHaveBeenCalled();
    });
  });

  it('disables the menu when the viewer lacks attachment:read', async () => {
    const restrictedOrg = initializeOrg({
      organization: {orgRole: 'member', access: []},
    }).organization;
    MockApiClient.addMockResponse({url: attachmentsUrl, body: [makeAttachment()]});

    render(<ProfileChunkAttachmentsButton />, {
      organization: restrictedOrg,
      initialRouterConfig: routerConfig,
    });

    expect(await screen.findByRole('button', {name: 'Attachments'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });
});
