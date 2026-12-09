import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  act,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {openAddManualPauseModal} from 'admin/components/addManualPauseModal';

describe('AddManualPauseModal', () => {
  const org = OrganizationFixture();

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('pauses the organization', async () => {
    const request = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/pause/`,
      method: 'PUT',
      body: {paused: true, reason: 'organization_pause'},
    });

    renderGlobalModal();
    act(() => openAddManualPauseModal({orgId: org.slug}));

    expect(await screen.findByRole('heading', {name: 'Add Pause'})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Pause'}));

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        `/organizations/${org.slug}/pause/`,
        expect.objectContaining({method: 'PUT', data: {reasonSuffix: null}})
      )
    );
  });

  it('pauses a data category of a project with a reason suffix', async () => {
    const request = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/projects/frontend/category-pauses/replay/`,
      method: 'PUT',
      body: {category: 'replay', reason: 'project_category_pause_growth_limits'},
    });

    renderGlobalModal();
    act(() => openAddManualPauseModal({orgId: org.slug, project: {slug: 'frontend'}}));

    await userEvent.click(await screen.findByRole('combobox', {name: 'Data Category'}));
    await userEvent.click(screen.getByRole('option', {name: 'Session Replays'}));
    expect(screen.getByText('project_category_pause_growth_limits')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('radio', {name: /Growth limits/}));
    await userEvent.click(screen.getByRole('button', {name: 'Pause'}));

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        `/organizations/${org.slug}/projects/frontend/category-pauses/replay/`,
        expect.objectContaining({method: 'PUT', data: {reasonSuffix: 'growth_limits'}})
      )
    );
  });

  it('shows the error of the API', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/pause/`,
      method: 'PUT',
      statusCode: 400,
      body: {
        detail: "The organization's plan has no data categories that can be paused.",
      },
    });

    renderGlobalModal();
    act(() => openAddManualPauseModal({orgId: org.slug}));

    await userEvent.click(await screen.findByRole('button', {name: 'Pause'}));

    expect(
      await screen.findByText(
        "The organization's plan has no data categories that can be paused."
      )
    ).toBeInTheDocument();
  });
});
