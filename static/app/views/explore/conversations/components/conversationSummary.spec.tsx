import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, within} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import {ConversationSummary} from './conversationSummary';

const SESSION_ID = '6361289d-8b9b-49eb-ad8e-3dd10d34df7f';
const LATER_SESSION_ID = 'a1b2c3d4-0000-4000-8000-000000000001';

function renderSummary({
  features = ['sessions-v2'],
  user = null,
}: {features?: string[]; user?: Parameters<typeof ConversationSummary>[0]['user']} = {}) {
  const organization = OrganizationFixture({features});
  return render(
    <ConversationSummary conversationId="conv-1" nodes={[]} stats={null} user={user} />,
    {organization}
  );
}

describe('ConversationSummary session and user chips', () => {
  beforeEach(() => {
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {period: '24h', start: null, end: null, utc: null},
    });
    MockApiClient.clearMockResponses();
  });

  it('links the session and its user to the session and user pages', async () => {
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [{'session.id': SESSION_ID, 'user.id': 'cust-4217', 'min(timestamp)': 1}],
      },
    });
    renderSummary({
      user: {field: 'user.email', value: 'cust-4217@example.com', isScrubbed: false},
    });

    const details = await screen.findByRole('list', {name: 'Conversation details'});
    expect(
      await within(details).findByRole('link', {name: 'Session 6361289d'})
    ).toHaveAttribute(
      'href',
      `/organizations/org-slug/explore/users/sessions/${SESSION_ID}/`
    );
    expect(
      within(details).getByRole('link', {name: 'User cust-4217@example.com'})
    ).toHaveAttribute('href', '/organizations/org-slug/explore/users/cust-4217/');
    expect(request).toHaveBeenCalledWith(
      '/organizations/org-slug/events/',
      expect.objectContaining({
        query: expect.objectContaining({
          dataset: 'spans',
          query: 'has:session.id gen_ai.conversation.id:conv-1',
        }),
      })
    );
  });

  it('lists every session a conversation continued in', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {'session.id': SESSION_ID, 'user.id': 'cust-4217'},
          {'session.id': LATER_SESSION_ID, 'user.id': 'cust-4217'},
        ],
      },
    });
    renderSummary();

    const details = await screen.findByRole('list', {name: 'Conversation details'});
    expect(
      await within(details).findByRole('link', {name: 'Session 6361289d'})
    ).toBeInTheDocument();
    expect(within(details).getByRole('link', {name: 'Session a1b2c3d4'})).toHaveAttribute(
      'href',
      `/organizations/org-slug/explore/users/sessions/${LATER_SESSION_ID}/`
    );
    expect(
      within(details).getByRole('link', {name: 'User cust-4217'})
    ).toBeInTheDocument();
  });

  it('keeps the user as text without sessions v2', async () => {
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    renderSummary({
      features: [],
      user: {field: 'user.email', value: 'cust-4217@example.com', isScrubbed: false},
    });

    const details = await screen.findByRole('list', {name: 'Conversation details'});
    expect(await within(details).findByText('cust-4217@example.com')).toBeInTheDocument();
    expect(within(details).queryByRole('link')).not.toBeInTheDocument();
    expect(request).not.toHaveBeenCalled();
  });
});
