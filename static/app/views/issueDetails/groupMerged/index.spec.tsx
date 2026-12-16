import {QueryClientProvider} from '@tanstack/react-query';
import {DetailedEventsFixture} from 'sentry-fixture/events';
import {GroupFixture} from 'sentry-fixture/group';
import {ProjectFixture} from 'sentry-fixture/project';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {
  act,
  cleanup,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {GroupMergedView} from 'sentry/views/issueDetails/groupMerged';

describe('GroupMergedView', () => {
  const events = DetailedEventsFixture();
  const group = GroupFixture();
  const project = ProjectFixture();
  const hashesUrl = `/organizations/org-slug/issues/${group.id}/hashes/`;
  const pageLinks =
    '<http://localhost/api/0/issues/1/hashes/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1", ' +
    '<http://localhost/api/0/issues/1/hashes/?cursor=0:50:0>; rel="next"; results="false"; cursor="0:50:0"';
  const mergedFingerprints = [
    {latestEvent: events[0], id: '2c4887696f708c476a81ce4e834c4b02', mergedBySeer: true},
    {latestEvent: events[1], id: 'e05da55328a860b21f62e371f0a7507d'},
  ];

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it.each([true, false])(
    'refetches after an empty unmerge response and keeps the checkbox disabled (tracked: %s)',
    async tracked => {
      MockApiClient.addMockResponse({url: hashesUrl, body: mergedFingerprints});
      MockApiClient.addMockResponse({
        url: hashesUrl,
        method: 'PUT',
        statusCode: 202,
        body: null,
      });
      render(<GroupMergedView project={project} groupId={group.id} />);
      renderGlobalModal();

      const first = mergedFingerprints[0]!;
      const checkboxName = `Select fingerprint ${first.id}`;
      await userEvent.click(await screen.findByRole('checkbox', {name: checkboxName}));
      await userEvent.click(screen.getByRole('button', {name: 'Unmerge (1)'}));
      MockApiClient.addMockResponse({
        url: hashesUrl,
        body: [
          {
            ...first,
            latestEvent: {...first.latestEvent, title: 'After refetch'},
            pendingOperation: tracked ? {kind: 'unmerge', id: '17'} : undefined,
          },
          mergedFingerprints[1],
        ],
      });
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
      expect(await screen.findByText('After refetch')).toBeInTheDocument();
      expect(screen.getByRole('checkbox', {name: checkboxName})).toBeDisabled();
      expect(screen.queryAllByText('Being unmerged')).toHaveLength(tracked ? 1 : 0);
    }
  );

  it('restores both pending labels on visible fingerprints after reopening the view', async () => {
    const pending = [
      {...mergedFingerprints[0], pendingOperation: {kind: 'unmerge', id: '17'}},
      {
        id: 'incoming',
        latestEvent: events[1],
        pendingOperation: {kind: 'merge', id: '18'},
      },
      mergedFingerprints[1],
      {id: 'other', latestEvent: events[0]},
      {
        id: 'no-retained-event',
        latestEvent: null,
        pendingOperation: {kind: 'merge', id: '18'},
      },
    ];
    MockApiClient.addMockResponse({url: hashesUrl, body: pending});
    const queryClient = makeTestQueryClient();
    const view = () =>
      render(
        <QueryClientProvider client={queryClient}>
          <GroupMergedView project={project} groupId={group.id} />
        </QueryClientProvider>
      );
    const first = view();
    expect(await screen.findByText('Being unmerged')).toBeInTheDocument();
    first.unmount();
    const failedRefetch = MockApiClient.addMockResponse({
      url: hashesUrl,
      statusCode: 503,
    });
    const second = view();
    await waitFor(() => {
      expect(failedRefetch).toHaveBeenCalledTimes(1);
      expect(queryClient.isFetching()).toBe(0);
    });
    expect(await screen.findByText('Being merged')).toBeInTheDocument();
    expect(screen.getByText('Being unmerged')).toBeInTheDocument();
    expect(
      screen.getByRole('checkbox', {name: 'Select fingerprint incoming'})
    ).toBeDisabled();
    expect(
      screen.getByRole('checkbox', {
        name: `Select fingerprint ${mergedFingerprints[0]!.id}`,
      })
    ).toBeDisabled();
    expect(
      screen.queryByRole('checkbox', {name: 'Select fingerprint no-retained-event'})
    ).not.toBeInTheDocument();
    await userEvent.click(
      screen.getByRole('checkbox', {name: 'Select fingerprint other'})
    );
    expect(screen.getByRole('button', {name: 'Unmerge (1)'})).toBeEnabled();
    second.unmount();
    MockApiClient.addMockResponse({url: hashesUrl, body: mergedFingerprints});
    view();
    await waitFor(() =>
      expect(
        screen.getByRole('checkbox', {
          name: `Select fingerprint ${mergedFingerprints[0]!.id}`,
        })
      ).toBeEnabled()
    );
    expect(screen.queryByText('Being unmerged')).not.toBeInTheDocument();
    expect(screen.queryByText('Being merged')).not.toBeInTheDocument();
  });

  describe('while a move is in progress', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });
    afterEach(async () => {
      try {
        cleanup();
        await act(() => jest.runOnlyPendingTimersAsync());
      } finally {
        jest.useRealTimers();
      }
    });
    it('fetches the hashes once while the view stays open', async () => {
      const getHashes = MockApiClient.addMockResponse({
        url: hashesUrl,
        body: [
          {...mergedFingerprints[0], pendingOperation: {kind: 'merge', id: '9'}},
          mergedFingerprints[1],
        ],
      });
      render(<GroupMergedView project={project} groupId={group.id} />);
      expect(await screen.findByText('Being merged')).toBeInTheDocument();
      await act(() => jest.advanceTimersByTimeAsync(60_000));
      expect(getHashes).toHaveBeenCalledTimes(1);
    });
  });

  it('shows the loading error when the first request fails', async () => {
    MockApiClient.addMockResponse({url: hashesUrl, statusCode: 503});
    render(<GroupMergedView project={project} groupId={group.id} />);

    expect(
      await screen.findByText('Unable to load merged events, please try again later')
    ).toBeInTheDocument();
  });

  it('renders merged groups', async () => {
    MockApiClient.addMockResponse({
      url: hashesUrl,
      body: mergedFingerprints,
      headers: {Link: pageLinks},
    });

    render(<GroupMergedView project={project} groupId={group.id} />);

    const links = await screen.findAllByRole('link', {name: 'Latest event'});
    expect(links).toHaveLength(mergedFingerprints.length);
    expect(links[0]).toHaveAttribute(
      'href',
      '/organizations/org-slug/issues/268/events/904/?project=1&referrer=merged-item'
    );
    const showFingerprint = screen.getByRole('button', {
      name: `Show ${mergedFingerprints[0]!.id} fingerprints`,
    });

    const title = await screen.findByText('Fingerprints included in this issue');
    expect(title).toBeInTheDocument();
    expect(screen.getByText(/Merged by Sentry/)).toBeInTheDocument();
    expect(screen.queryByText(mergedFingerprints[0]!.id)).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {
        name: `Copy fingerprint ${mergedFingerprints[0]!.id} to clipboard`,
      })
    ).not.toBeInTheDocument();

    await userEvent.click(showFingerprint);

    expect(
      await screen.findByText(`Fingerprint ${mergedFingerprints[0]!.id}`)
    ).toBeInTheDocument();
  });
});
