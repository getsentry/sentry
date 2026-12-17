import {EventFixture} from 'sentry-fixture/event';
import {EventEntryFixture} from 'sentry-fixture/eventEntry';
import {GroupFixture} from 'sentry-fixture/group';
import {ProjectFixture} from 'sentry-fixture/project';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import type {SharedViewOrganization} from 'sentry/types/organization';

import {SharedEventContent} from './sharedEventContent';

describe('SharedEventContent', () => {
  const organization: SharedViewOrganization = {slug: 'test-org', features: []};
  const project = ProjectFixture();
  const group = GroupFixture();
  const originalConfig = ConfigStore.getState();

  afterEach(() => {
    ConfigStore.loadInitialData(originalConfig);
  });

  it('shows event evidence to a signed-out visitor', () => {
    ConfigStore.set('isAuthenticated', false);
    ConfigStore.set('user', UserFixture({id: '', isAuthenticated: false}));
    const event = EventFixture({
      occurrence: {
        type: 1,
        evidenceData: {},
        evidenceDisplay: [{name: 'Transaction', value: '/checkout/'}],
      },
    });

    render(
      <SharedEventContent
        organization={organization}
        project={project}
        group={group}
        event={event}
      />
    );

    expect(screen.getByText('/checkout/')).toBeInTheDocument();
  });

  it('renders event entries', () => {
    render(
      <SharedEventContent
        organization={organization}
        project={project}
        group={group}
        event={EventFixture({entries: [EventEntryFixture()]})}
      />
    );

    expect(screen.getByText(/message/i)).toBeInTheDocument();
  });

  it('renders latest event not available when no event', () => {
    render(
      <SharedEventContent
        organization={organization}
        project={project}
        group={group}
        event={undefined}
      />
    );

    expect(screen.getByText('Latest Event Not Available')).toBeInTheDocument();
  });

  it('renders user feedback when present', () => {
    render(
      <SharedEventContent
        organization={organization}
        project={project}
        group={group}
        event={EventFixture({
          userReport: {
            comments: 'This is broken!',
            dateCreated: '2024-01-01',
            email: 'user@example.com',
            eventID: '1',
            id: '1',
            issue: null,
            name: 'Test User',
            user: null,
          },
          entries: [],
        })}
      />
    );

    expect(screen.getByText('This is broken!')).toBeInTheDocument();
  });
});
