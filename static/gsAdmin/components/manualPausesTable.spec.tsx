import {OrganizationFixture} from 'sentry-fixture/organization';

import {ManualPauseFixture} from 'getsentry-test/fixtures/manualPause';
import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {ManualPausesTable} from 'admin/components/manualPausesTable';

describe('ManualPausesTable', () => {
  const org = OrganizationFixture();
  const url = `/_admin/customers/${org.slug}/pauses/`;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('lists the organization pause and the project pauses', async () => {
    MockApiClient.addMockResponse({
      url,
      body: [
        ManualPauseFixture(),
        ManualPauseFixture({
          id: '2',
          project: {id: '1', slug: 'frontend'},
          category: 'replay',
          reason: 'project_category_pause',
        }),
        ManualPauseFixture({
          id: '3',
          project: {id: '2', slug: 'backend'},
          category: 'error',
          reason: 'project_category_pause_growth_limits',
        }),
      ],
    });

    render(<ManualPausesTable orgId={org.slug} />);

    const orgRow = await screen.findByRole('row', {name: /All projects/});
    expect(within(orgRow).getByText('All categories')).toBeInTheDocument();
    expect(within(orgRow).getByText('organization_pause')).toBeInTheDocument();

    const frontendRow = screen.getByRole('row', {name: /frontend/});
    expect(within(frontendRow).getByText('Session Replays')).toBeInTheDocument();
    expect(within(frontendRow).getByRole('link', {name: 'frontend'})).toHaveAttribute(
      'href',
      `/_admin/customers/${org.slug}/projects/frontend/`
    );
    expect(screen.getByRole('row', {name: /backend/})).toBeInTheDocument();
  });

  it('requests only the pauses that apply to a project', async () => {
    const mock = MockApiClient.addMockResponse({
      url,
      body: [
        ManualPauseFixture(),
        ManualPauseFixture({
          id: '2',
          project: {id: '1', slug: 'frontend'},
          category: 'replay',
        }),
      ],
    });

    render(<ManualPausesTable orgId={org.slug} project={{id: '1', slug: 'frontend'}} />);

    const frontendRow = await screen.findByRole('row', {name: /frontend/});
    expect(within(frontendRow).queryByRole('link')).not.toBeInTheDocument();
    expect(mock).toHaveBeenCalledWith(
      url,
      expect.objectContaining({data: expect.objectContaining({project: '1'})})
    );
  });

  it('refetches when the project changes', async () => {
    const mock = MockApiClient.addMockResponse({url, body: [ManualPauseFixture()]});

    const {rerender} = render(
      <ManualPausesTable orgId={org.slug} project={{id: '1', slug: 'frontend'}} />
    );
    expect(await screen.findByRole('row', {name: /All projects/})).toBeInTheDocument();

    rerender(<ManualPausesTable orgId={org.slug} project={{id: '2', slug: 'backend'}} />);

    await waitFor(() =>
      expect(mock).toHaveBeenLastCalledWith(
        url,
        expect.objectContaining({data: expect.objectContaining({project: '2'})})
      )
    );
  });

  it('removes the organization pause', async () => {
    MockApiClient.addMockResponse({url, body: [ManualPauseFixture()]});
    const remove = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/pause/`,
      method: 'DELETE',
      statusCode: 204,
    });

    render(<ManualPausesTable orgId={org.slug} />);
    renderGlobalModal();

    const orgRow = await screen.findByRole('row', {name: /All projects/});
    await userEvent.click(within(orgRow).getByRole('button', {name: 'Remove'}));
    await userEvent.click(await screen.findByRole('button', {name: 'Remove Pause'}));

    await waitFor(() => expect(remove).toHaveBeenCalled());
  });

  it('removes a project category pause', async () => {
    MockApiClient.addMockResponse({
      url,
      body: [
        ManualPauseFixture({
          id: '2',
          project: {id: '1', slug: 'frontend'},
          category: 'replay',
        }),
      ],
    });
    const remove = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/projects/frontend/category-pauses/replay/`,
      method: 'DELETE',
      statusCode: 204,
    });

    render(<ManualPausesTable orgId={org.slug} />);
    renderGlobalModal();

    const row = await screen.findByRole('row', {name: /frontend/});
    await userEvent.click(within(row).getByRole('button', {name: 'Remove'}));
    expect(
      await screen.findByText('Start accepting Session Replays of frontend again?')
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Remove Pause'}));

    await waitFor(() => expect(remove).toHaveBeenCalled());
  });
});
