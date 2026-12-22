import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import type {Organization} from 'sentry/types/organization';
import {getDiscoverQueriesUrl} from 'sentry/utils/discover/urls';
import {SavedQueryButtonGroup} from 'sentry/views/discover/savedQuery';

function mount(organization: Organization, disabled = false) {
  return render(
    <SavedQueryButtonGroup
      organization={organization}
      disabled={disabled}
      queryDataLoading={false}
    />
  );
}

describe('Discover > SaveQueryButtonGroup', () => {
  let organization: Organization;

  beforeEach(() => {
    organization = OrganizationFixture({features: ['discover-query']});
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
  });

  it('renders the Saved Queries button linking to the saved queries page', () => {
    mount(organization);

    const button = screen.getByTestId('discover2-savedquery-button-view-saved');
    expect(button).toBeInTheDocument();
    expect(button).toHaveTextContent('Saved Queries');
    expect(button).toHaveAttribute('href', getDiscoverQueriesUrl(organization));
  });

  it('disables the Saved Queries button when disabled', () => {
    mount(organization, true);

    expect(screen.getByTestId('discover2-savedquery-button-view-saved')).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it('disables the Saved Queries button without the discover-query feature', () => {
    const orgWithoutFeature = OrganizationFixture({features: []});

    mount(orgWithoutFeature);

    expect(screen.getByTestId('discover2-savedquery-button-view-saved')).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });
});
