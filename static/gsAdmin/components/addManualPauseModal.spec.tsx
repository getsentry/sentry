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
    const onSuccess = jest.fn();
    const request = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/pause/`,
      method: 'PUT',
      body: {paused: true, reason: 'organization_pause'},
    });

    renderGlobalModal();
    act(() => openAddManualPauseModal({orgId: org.slug, onSuccess}));

    expect(
      await screen.findByRole('heading', {name: 'Pause All Projects'})
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Pause'}));

    await waitFor(() => expect(onSuccess).toHaveBeenCalled());
    expect(request).toHaveBeenCalledWith(
      `/organizations/${org.slug}/pause/`,
      expect.objectContaining({method: 'PUT', data: {reasonSuffix: null}})
    );
  });

  it('pauses a data category of a project with a reason suffix', async () => {
    const onSuccess = jest.fn();
    const request = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/projects/frontend/category-pauses/replay/`,
      method: 'PUT',
      body: {category: 'replay', reason: 'project_category_pause_growth_limits'},
    });

    renderGlobalModal();
    act(() =>
      openAddManualPauseModal({
        orgId: org.slug,
        project: {id: '1', slug: 'frontend'},
        onSuccess,
      })
    );

    await userEvent.click(await screen.findByRole('combobox', {name: 'Data Category'}));
    await userEvent.click(screen.getByRole('option', {name: 'Session Replays'}));
    await userEvent.click(screen.getByRole('combobox', {name: 'Reason Suffix'}));
    await userEvent.click(screen.getByRole('option', {name: 'Growth limits'}));
    await userEvent.click(screen.getByRole('button', {name: 'Pause'}));

    await waitFor(() => expect(onSuccess).toHaveBeenCalled());
    expect(request).toHaveBeenCalledWith(
      `/organizations/${org.slug}/projects/frontend/category-pauses/replay/`,
      expect.objectContaining({method: 'PUT', data: {reasonSuffix: 'growth_limits'}})
    );
  });

  it('requires a data category for a project', async () => {
    const onSuccess = jest.fn();

    renderGlobalModal();
    act(() =>
      openAddManualPauseModal({
        orgId: org.slug,
        project: {id: '1', slug: 'frontend'},
        onSuccess,
      })
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Pause'}));

    expect(await screen.findByText('Select a data category')).toBeInTheDocument();
    expect(onSuccess).not.toHaveBeenCalled();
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
    act(() => openAddManualPauseModal({orgId: org.slug, onSuccess: jest.fn()}));

    await userEvent.click(await screen.findByRole('button', {name: 'Pause'}));

    expect(
      await screen.findByText(
        "The organization's plan has no data categories that can be paused."
      )
    ).toBeInTheDocument();
  });
});
