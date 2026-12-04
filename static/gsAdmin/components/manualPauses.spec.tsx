import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, waitFor, within} from 'sentry-test/reactTestingLibrary';

import {DataCategory} from 'sentry/types/core';

import {CategoryPauseNotice, ManualPausesTable} from 'admin/components/manualPauses';

describe('ManualPauses', () => {
  const org = OrganizationFixture();
  const url = `/_admin/customers/${org.slug}/pauses/`;
  const organizationPause = {
    categories: ['error', 'replay'],
    dateCreated: '2026-12-01T10:00:00Z',
    reason: 'organization_pause',
  };
  const projectPauses = [
    {
      category: 'replay',
      dateCreated: '2026-12-02T10:00:00Z',
      project: {id: '1', slug: 'frontend'},
      reason: 'project_category_pause',
    },
    {
      category: 'error',
      dateCreated: '2026-12-03T10:00:00Z',
      project: {id: '2', slug: 'backend'},
      reason: 'project_category_pause_growth_limits',
    },
  ];

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  describe('ManualPausesTable', () => {
    it('lists the organization pause and every project pause', async () => {
      MockApiClient.addMockResponse({
        url,
        body: {enabled: true, organizationPause, projectPauses},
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
      expect(screen.queryByText(/Manual pauses are turned off/)).not.toBeInTheDocument();
    });

    it('lists only the pauses that apply to a project', async () => {
      MockApiClient.addMockResponse({
        url,
        body: {enabled: true, organizationPause, projectPauses},
      });

      render(<ManualPausesTable orgId={org.slug} projectId="2" />);

      expect(await screen.findByRole('row', {name: /All projects/})).toBeInTheDocument();
      expect(screen.getByRole('row', {name: /backend/})).toBeInTheDocument();
      expect(screen.queryByRole('row', {name: /frontend/})).not.toBeInTheDocument();
    });

    it('shows an empty state without pauses', async () => {
      MockApiClient.addMockResponse({
        url,
        body: {enabled: true, organizationPause: null, projectPauses: []},
      });

      render(<ManualPausesTable orgId={org.slug} />);

      expect(await screen.findByText('No ingestion pauses')).toBeInTheDocument();
    });

    it('warns that pauses are not enforced while they are turned off', async () => {
      MockApiClient.addMockResponse({
        url,
        body: {enabled: false, organizationPause: null, projectPauses},
      });

      render(<ManualPausesTable orgId={org.slug} />);

      expect(await screen.findByText(/Manual pauses are turned off/)).toBeInTheDocument();
    });
  });

  describe('CategoryPauseNotice', () => {
    it('shows an organization pause of the category', async () => {
      MockApiClient.addMockResponse({
        url,
        body: {enabled: true, organizationPause, projectPauses},
      });

      render(<CategoryPauseNotice orgId={org.slug} category={DataCategory.REPLAYS} />);

      expect(
        await screen.findByText(/Paused for the whole organization since/)
      ).toBeInTheDocument();
    });

    it('lists the projects that pause the category', async () => {
      MockApiClient.addMockResponse({
        url,
        body: {enabled: true, organizationPause: null, projectPauses},
      });

      render(<CategoryPauseNotice orgId={org.slug} category={DataCategory.REPLAYS} />);

      expect(
        await screen.findByText('Paused in 1 project: frontend.')
      ).toBeInTheDocument();
    });

    it('renders nothing when the category is not paused', async () => {
      const mock = MockApiClient.addMockResponse({
        url,
        body: {enabled: true, organizationPause: null, projectPauses},
      });

      const {container} = render(
        <CategoryPauseNotice orgId={org.slug} category={DataCategory.ATTACHMENTS} />
      );

      await waitFor(() => expect(mock).toHaveBeenCalled());
      expect(container).toBeEmptyDOMElement();
    });
  });
});
