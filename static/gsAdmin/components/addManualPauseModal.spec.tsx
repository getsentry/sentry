import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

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
        expect.objectContaining({method: 'PUT'})
      )
    );
  });

  it('pauses a data category of a project', async () => {
    const request = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/projects/frontend/category-pauses/replay/`,
      method: 'PUT',
      body: {category: 'replay', reason: 'project_category_pause'},
    });

    renderGlobalModal();
    act(() => openAddManualPauseModal({orgId: org.slug, project: {slug: 'frontend'}}));

    await userEvent.click(await screen.findByRole('combobox', {name: 'Data Category'}));
    await userEvent.click(screen.getByRole('option', {name: 'Session Replays'}));
    await userEvent.click(screen.getByRole('button', {name: 'Pause'}));

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        `/organizations/${org.slug}/projects/frontend/category-pauses/replay/`,
        expect.objectContaining({method: 'PUT'})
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
