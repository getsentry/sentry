import {OrganizationFixture} from 'sentry-fixture/organization';

import {ManualPauseFixture} from 'getsentry-test/fixtures/manualPause';
import {render, screen, waitFor, within} from 'sentry-test/reactTestingLibrary';

import {ManualPausesNotice} from 'admin/components/manualPausesNotice';

describe('ManualPausesNotice', () => {
  const org = OrganizationFixture();
  const url = `/_admin/customers/${org.slug}/pauses/`;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('shows an organization pause', async () => {
    MockApiClient.addMockResponse({
      url,
      body: [
        ManualPauseFixture(),
        ManualPauseFixture({
          id: '2',
          project: {id: '1', slug: 'frontend'},
          category: 'replay',
        }),
      ],
      headers: {'X-Hits': '2'},
    });

    render(<ManualPausesNotice orgId={org.slug} />);

    expect(
      await screen.findByText(/Ingestion is paused for the whole organization since/)
    ).toBeInTheDocument();
    expect(screen.queryByText(/frontend/)).not.toBeInTheDocument();
  });

  it('groups project pauses by category', async () => {
    const mock = MockApiClient.addMockResponse({
      url,
      body: [
        ManualPauseFixture({project: {id: '1', slug: 'frontend'}, category: 'replay'}),
        ManualPauseFixture({
          id: '2',
          project: {id: '2', slug: 'backend'},
          category: 'replay',
        }),
        ManualPauseFixture({
          id: '3',
          project: {id: '2', slug: 'backend'},
          category: 'error',
        }),
      ],
      headers: {'X-Hits': '5'},
    });

    render(<ManualPausesNotice orgId={org.slug} />);

    const [replays, errors] = await screen.findAllByRole('listitem');
    expect(replays).toHaveTextContent('Session Replays: frontend, backend');
    expect(within(replays!).getByRole('link', {name: 'frontend'})).toHaveAttribute(
      'href',
      `/_admin/customers/${org.slug}/projects/frontend/`
    );
    expect(errors).toHaveTextContent('Errors: backend');
    expect(
      screen.getByText(/2 more pauses are listed under Ingestion Pauses/)
    ).toBeInTheDocument();
    expect(mock).toHaveBeenCalledTimes(1);
  });

  it('renders nothing when nothing is paused', async () => {
    const mock = MockApiClient.addMockResponse({url, body: [], headers: {'X-Hits': '0'}});

    const {container} = render(<ManualPausesNotice orgId={org.slug} />);

    await waitFor(() => expect(mock).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
