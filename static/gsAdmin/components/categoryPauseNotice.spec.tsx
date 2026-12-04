import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  ManualPauseFixture,
  OrganizationManualPauseFixture,
} from 'getsentry-test/fixtures/manualPause';
import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {DataCategory} from 'sentry/types/core';

import {CategoryPauseNotice} from 'admin/components/categoryPauseNotice';

describe('CategoryPauseNotice', () => {
  const org = OrganizationFixture();
  const url = `/_admin/customers/${org.slug}/pauses/`;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('shows an organization pause of the category', async () => {
    MockApiClient.addMockResponse({
      url,
      body: [OrganizationManualPauseFixture(), ManualPauseFixture()],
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
      body: [ManualPauseFixture()],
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
    const mock = MockApiClient.addMockResponse({url, body: [], headers: {'X-Hits': '0'}});

    const {container} = render(
      <CategoryPauseNotice orgId={org.slug} category={DataCategory.ATTACHMENTS} />
    );

    await waitFor(() => expect(mock).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
