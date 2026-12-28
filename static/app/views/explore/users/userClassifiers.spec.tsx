import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import {UserClassifierHistory} from './userClassifiers';

const organization = OrganizationFixture({features: ['sessions-v2', 'classifiers-ui']});
const base = `/organizations/${organization.slug}`;

describe('UserClassifierHistory', () => {
  beforeEach(() => {
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {period: '7d', start: null, end: null, utc: null},
    });
    MockApiClient.clearMockResponses();
  });

  it('shows the matched session count before the sessions looked at', async () => {
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/users/cust-4217/classifiers/`,
      body: {
        models: [],
        summary: [
          {
            attribute: 'user_frustrated',
            label: 'User frustrated',
            matched: 1,
            polarity: 'negative',
            sessions: 2,
          },
        ],
        verdicts: [],
      },
    });

    render(<UserClassifierHistory userId="cust-4217" />, {organization});

    expect(await screen.findByText('matched 1 of 2 sessions')).toBeInTheDocument();
  });
});
