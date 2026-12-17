import {EventFixture} from 'sentry-fixture/event';
import {FeedbackIssueFixture} from 'sentry-fixture/feedbackIssue';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {FeedbackApiOptions} from 'sentry/components/feedback/useFeedbackApiOptions';
import {GroupStatus} from 'sentry/types/group';

import {FeedbackActions} from './feedbackActions';

describe('FeedbackActions', () => {
  const organization = OrganizationFixture();
  const project = ProjectFixture();
  const event = EventFixture();

  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/users/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/events/${event.id}/owners/`,
      body: {owners: [], rules: []},
    });
  });

  it.each([
    {status: GroupStatus.UNRESOLVED, label: 'Mark as Spam'},
    {status: GroupStatus.IGNORED, label: 'Move to Inbox'},
  ])('shows $label only in the header when there is space', async ({status, label}) => {
    render(
      <FeedbackApiOptions organization={organization}>
        <FeedbackActions
          compact={false}
          eventData={event}
          feedbackItem={FeedbackIssueFixture({project, status})}
        />
      </FeedbackApiOptions>
    );

    expect(screen.getByRole('button', {name: label})).toBeEnabled();
    await userEvent.click(screen.getByRole('button', {name: 'More feedback actions'}));
    expect(
      await screen.findByRole('menuitemradio', {name: 'Copy as Markdown'})
    ).toBeVisible();
    expect(screen.queryByRole('menuitemradio', {name: label})).not.toBeInTheDocument();
  });

  it('keeps spam and resolve actions in the compact menu', async () => {
    render(
      <FeedbackApiOptions organization={organization}>
        <FeedbackActions
          compact
          eventData={event}
          feedbackItem={FeedbackIssueFixture({project})}
        />
      </FeedbackApiOptions>
    );

    expect(screen.queryByRole('button', {name: 'Mark as Spam'})).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'More feedback actions'}));
    expect(
      await screen.findByRole('menuitemradio', {name: 'Mark as Spam'})
    ).toBeVisible();
    expect(screen.getByRole('menuitemradio', {name: 'Resolve'})).toBeVisible();
  });
});
