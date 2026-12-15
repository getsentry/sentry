import {EventAttachmentFixture} from 'sentry-fixture/eventAttachment';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {TagsFixture} from 'sentry-fixture/tags';

import {act, render, screen} from 'sentry-test/reactTestingLibrary';

import {GroupDataContextProvider} from 'sentry/views/issueDetails/groupDataContext';

import {AttachmentsBadge} from './attachmentsBadge';

describe('AttachmentsBadge', () => {
  const organization = OrganizationFixture();
  const group = GroupFixture();

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${group.id}/tags/`,
      body: TagsFixture(),
      method: 'GET',
    });
  });

  it('does not show up if there are no attachments', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${group.id}/attachments/`,
      body: [],
    });

    const {container} = render(
      <GroupDataContextProvider group={group} project={group.project}>
        <AttachmentsBadge group={group} />
      </GroupDataContextProvider>
    );

    // Wait for requests to finish
    await act(tick);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders 1 when there is only 1 attachment', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${group.id}/attachments/`,
      body: [EventAttachmentFixture()],
    });

    render(
      <GroupDataContextProvider group={group} project={group.project}>
        <AttachmentsBadge group={group} />
      </GroupDataContextProvider>
    );

    expect(
      await screen.findByRole('button', {name: "View this issue's attachments"})
    ).toBeInTheDocument();
  });

  it('renders the total count across all pages', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${group.id}/attachments/`,
      body: [EventAttachmentFixture()],
      headers: {'X-Hits': '25'},
    });

    render(
      <GroupDataContextProvider group={group} project={group.project}>
        <AttachmentsBadge group={group} />
      </GroupDataContextProvider>
    );

    expect(
      await screen.findByRole('button', {name: "View this issue's attachments"})
    ).toHaveTextContent('25 Attachments');
  });

  it('renders 100+ when there are more than 100 attachments', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${group.id}/attachments/`,
      body: [EventAttachmentFixture()],
      headers: {'X-Hits': '101'},
    });

    render(
      <GroupDataContextProvider group={group} project={group.project}>
        <AttachmentsBadge group={group} />
      </GroupDataContextProvider>
    );

    const button = await screen.findByRole('button', {
      name: "View this issue's attachments",
    });
    expect(button).toHaveTextContent('100+ Attachments');
    expect(button).toHaveAttribute('href', expect.stringContaining('/attachments/'));
  });
});
