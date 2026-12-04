import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, waitFor, within} from 'sentry-test/reactTestingLibrary';

import {DataCategory} from 'sentry/types/core';

import {CategoryPauseNotice, ManualPausesTable} from 'admin/components/manualPauses';

describe('ManualPauses', () => {
  const org = OrganizationFixture();
  const url = `/_admin/customers/${org.slug}/pauses/`;
  const organizationPause = {
    id: '1',
    project: null,
    categories: ['error', 'replay'],
    dateCreated: '2026-12-01T10:00:00Z',
    reason: 'organization_pause',
  };
  const frontendPause = {
    id: '2',
    project: {id: '1', slug: 'frontend'},
    categories: ['replay'],
    dateCreated: '2026-12-02T10:00:00Z',
    reason: 'project_category_pause',
  };
  const backendPause = {
    id: '3',
    project: {id: '2', slug: 'backend'},
    categories: ['error'],
    dateCreated: '2026-12-03T10:00:00Z',
    reason: 'project_category_pause_growth_limits',
  };

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  describe('ManualPausesTable', () => {
    it('lists the organization pause and the project pauses', async () => {
      MockApiClient.addMockResponse({
        url,
        body: [organizationPause, frontendPause, backendPause],
      });

      render(<ManualPausesTable orgId={org.slug} />);

      const orgRow = await screen.findByRole('row', {name: /All projects/});
      expect(within(orgRow).getByText('Errors, Session Replays')).toBeInTheDocument();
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
        body: [organizationPause, backendPause],
      });

      render(<ManualPausesTable orgId={org.slug} projectId="2" />);

      expect(await screen.findByRole('row', {name: /backend/})).toBeInTheDocument();
      expect(mock).toHaveBeenCalledWith(
        url,
        expect.objectContaining({data: expect.objectContaining({project: '2'})})
      );
    });
  });

  describe('CategoryPauseNotice', () => {
    it('shows an organization pause of the category', async () => {
      MockApiClient.addMockResponse({
        url,
        body: [organizationPause, frontendPause],
        headers: {'X-Hits': '2'},
      });

      render(<CategoryPauseNotice orgId={org.slug} category={DataCategory.REPLAYS} />);

      expect(
        await screen.findByText(/Paused for the whole organization since/)
      ).toBeInTheDocument();
    });

    it('lists the projects that pause the category', async () => {
      const mock = MockApiClient.addMockResponse({
        url,
        body: [frontendPause],
        headers: {'X-Hits': '5'},
      });

      render(<CategoryPauseNotice orgId={org.slug} category={DataCategory.REPLAYS} />);

      expect(
        await screen.findByText('Paused in 5 projects: frontend and 4 more.')
      ).toBeInTheDocument();
      expect(mock).toHaveBeenCalledWith(
        url,
        expect.objectContaining({query: expect.objectContaining({category: 'replay'})})
      );
    });

    it('renders nothing when the category is not paused', async () => {
      const mock = MockApiClient.addMockResponse({
        url,
        body: [],
        headers: {'X-Hits': '0'},
      });

      const {container} = render(
        <CategoryPauseNotice orgId={org.slug} category={DataCategory.ATTACHMENTS} />
      );

      await waitFor(() => expect(mock).toHaveBeenCalled());
      expect(container).toBeEmptyDOMElement();
    });
  });
});
