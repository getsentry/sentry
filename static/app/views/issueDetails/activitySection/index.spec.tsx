import * as Sentry from '@sentry/react';
import {ActivityFeedFixture} from 'sentry-fixture/activityFeed';
import {CommitFixture} from 'sentry-fixture/commit';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {PullRequestFixture} from 'sentry-fixture/pullRequest';
import {RepositoryFixture} from 'sentry-fixture/repository';
import {SentryAppFixture} from 'sentry-fixture/sentryApp';
import {TeamFixture} from 'sentry-fixture/team';
import {UserFixture} from 'sentry-fixture/user';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {ConfigStore} from 'sentry/stores/configStore';
import {GroupStore} from 'sentry/stores/groupStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {TeamStore} from 'sentry/stores/teamStore';
import type {GroupActivity} from 'sentry/types/group';
import {GroupActivityType, PriorityLevel} from 'sentry/types/group';
import {RepositoryStatus} from 'sentry/types/integrations';
import {ActivitySection} from 'sentry/views/issueDetails/activitySection';
import {GroupDataContextProvider} from 'sentry/views/issueDetails/groupDataContext';
import {GroupIdProvider} from 'sentry/views/issueDetails/groupIdContext';
import {ActivityDrawer} from 'sentry/views/issueDetails/sidebar/activityDrawer';

import {buildActivityFeedItems} from './activityLineItem/activityFeedItem';

function getCommentEditor(name = 'Add a comment') {
  const editor = screen.getByRole('combobox', {name});
  // user-event does not yet recognize contenteditable="plaintext-only".
  editor.setAttribute('contenteditable', 'true');
  return editor;
}

describe('ActivitySection', () => {
  const project = ProjectFixture();
  const user = UserFixture();
  const tenMinutesAgo = () => new Date(Date.now() - 10 * 60 * 1000).toISOString();
  ConfigStore.set('user', user);

  ProjectsStore.loadInitialData([project]);
  GroupStore.init();

  const group = GroupFixture({
    id: '1337',
    activity: [
      {
        type: GroupActivityType.NOTE,
        id: 'note-1',
        commentId: 'note-1',
        data: {text: 'Test Note'},
        dateCreated: '2020-01-01T00:00:00',
        user,
      },
    ],
    project,
  });

  GroupStore.add([group]);

  beforeEach(() => {
    jest.restoreAllMocks();
    TeamStore.reset();
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});
    localStorage.clear();
  });

  it('renders the input with a comment button', async () => {
    const comment = 'nice work friends';
    const postMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1337/comments/',
      method: 'POST',
      body: {
        id: 'note-2',
        commentId: 'note-2',
        user: UserFixture({id: '2'}),
        type: 'note',
        data: {text: comment},
        dateCreated: '2024-10-31T00:00:00.000000Z',
      },
    });

    render(
      <GroupDataContextProvider group={group} project={group.project}>
        <ActivitySection group={group} />
      </GroupDataContextProvider>
    );

    const commentInput = getCommentEditor();
    expect(commentInput).toBeInTheDocument();

    expect(
      screen.queryByRole('button', {name: 'Submit comment'})
    ).not.toBeInTheDocument();

    await userEvent.click(commentInput);

    const submitButton = screen.getByRole('button', {name: 'Submit comment'});
    expect(submitButton).toBeInTheDocument();

    expect(submitButton).toBeDisabled();
    await userEvent.type(commentInput, comment);
    expect(submitButton).toBeEnabled();

    await userEvent.click(submitButton);
    expect(postMock).toHaveBeenCalled();
  });

  it('allows submitting the comment field with hotkeys', async () => {
    const comment = 'nice work friends';
    const postMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1337/comments/',
      method: 'POST',
      body: {
        id: 'note-3',
        commentId: 'note-3',
        user: UserFixture({id: '2'}),
        type: 'note',
        data: {text: comment},
        dateCreated: '2024-10-31T00:00:00.000000Z',
      },
    });

    render(
      <GroupDataContextProvider group={group} project={group.project}>
        <ActivitySection group={group} />
      </GroupDataContextProvider>
    );

    const commentInput = getCommentEditor();
    await userEvent.type(commentInput, comment);
    await userEvent.keyboard('{Meta>}{Enter}{/Meta}');
    expect(postMock).toHaveBeenCalled();
  });

  it('uses loaded members for mentions in the drawer comment input', async () => {
    const mentionedUser = UserFixture({id: '42', name: 'Jane Doe'});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/members/',
      body: [{user: mentionedUser}],
    });
    const postMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1337/comments/',
      method: 'POST',
      body: {
        id: 'note-4',
        commentId: 'note-4',
        user: UserFixture({id: '2'}),
        type: 'note',
        data: {text: '@Jane Doe'},
        dateCreated: '2024-10-31T00:00:00.000000Z',
      },
    });

    render(
      <GroupDataContextProvider group={group} project={group.project}>
        <ActivitySection group={group} variant="standalone" />
      </GroupDataContextProvider>
    );

    await userEvent.type(getCommentEditor(), '@jane');
    await userEvent.click(await screen.findByRole('option', {name: /Jane Doe/}));
    await userEvent.click(screen.getByRole('button', {name: 'Comment'}));

    expect(postMock).toHaveBeenCalledWith(
      '/organizations/org-slug/issues/1337/comments/',
      expect.objectContaining({
        method: 'POST',
        data: {text: '**@Jane Doe** ', mentions: ['user:42']},
      })
    );
  });

  it('deletes only the referenced comment', async () => {
    jest.spyOn(toast, 'success');
    const note = ActivityFeedFixture({
      id: '987',
      commentId: '123',
      user,
      data: {text: 'Test Note'},
    });
    const resolution = ActivityFeedFixture({
      id: '123',
      type: GroupActivityType.SET_RESOLVED,
      data: {},
      user,
    });
    const deleteGroup = GroupFixture({...group, activity: [note, resolution]});
    const onActivityChange = jest.fn();

    const deleteMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1337/comments/123/',
      method: 'DELETE',
    });

    render(
      <GroupDataContextProvider group={deleteGroup} project={project}>
        <ActivitySection group={deleteGroup} onActivityChange={onActivityChange} />
      </GroupDataContextProvider>
    );
    renderGlobalModal();
    expect(await screen.findByText('Test Note')).toBeInTheDocument();

    expect(screen.getByRole('button', {name: 'Comment Actions'})).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Comment Actions'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Remove'}));

    expect(
      screen.getByText('Are you sure you want to remove this comment?')
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Remove comment'}));

    await waitFor(() => expect(deleteMock).toHaveBeenCalledTimes(1));
    expect(toast.success).toHaveBeenCalledWith('Comment removed');
    expect(onActivityChange).toHaveBeenCalledWith([resolution]);
  });

  it('keeps the comment and modal open when deletion fails', async () => {
    const errorGroup = GroupFixture({
      id: '1400',
      activity: [
        {
          type: GroupActivityType.NOTE,
          id: 'note-1',
          commentId: 'note-1',
          data: {text: 'Undeletable Note'},
          dateCreated: '2020-01-01T00:00:00',
          user,
        },
      ],
      project,
    });
    GroupStore.add([errorGroup]);
    const deleteMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1400/comments/note-1/',
      method: 'DELETE',
      statusCode: 500,
    });

    render(
      <GroupDataContextProvider group={errorGroup} project={errorGroup.project}>
        <ActivitySection group={errorGroup} />
      </GroupDataContextProvider>
    );
    renderGlobalModal();
    expect(await screen.findByText('Undeletable Note')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Comment Actions'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Remove'}));
    await userEvent.click(screen.getByRole('button', {name: 'Remove comment'}));

    await waitFor(() => expect(deleteMock).toHaveBeenCalledTimes(1));

    // The modal stays open with an error, and the comment is still present.
    expect(await screen.findByText('Failed to remove comment')).toBeInTheDocument();
    expect(screen.getByText('Undeletable Note')).toBeInTheDocument();
  });

  it('renders note markdown', async () => {
    const activityGroup = GroupFixture({
      id: '1338',
      activity: [
        {
          type: GroupActivityType.NOTE,
          id: 'note-1',
          commentId: 'note-1',
          data: {text: '**Bold Note** and [docs](https://docs.sentry.io/)'},
          dateCreated: tenMinutesAgo(),
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByTestId('activity-note-body')).toContainElement(
      screen.getByText('Bold Note').closest('strong')
    );
    expect(screen.getByRole('link', {name: 'docs'})).toHaveAttribute(
      'href',
      'https://docs.sentry.io/'
    );
    expect(screen.getByText('10min ago')).toBeInTheDocument();
  });

  it('plays uploaded comment videos inline', async () => {
    const videoUrl = '/api/0/organizations/org-slug/issues/1339/comment-attachments/5/';
    const videoGroup = GroupFixture({
      id: '1339',
      activity: [
        {
          type: GroupActivityType.NOTE,
          id: 'note-1',
          commentId: 'note-1',
          data: {
            text: `[video_1.mp4](${videoUrl}) and [docs](https://docs.sentry.io/) and [other](/api/0/organizations/../issues/1/comment-attachments/5/)`,
          },
          dateCreated: tenMinutesAgo(),
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={videoGroup} project={videoGroup.project}>
        <ActivitySection group={videoGroup} />
      </GroupDataContextProvider>
    );

    const videos = await screen.findAllByTestId('note-video');
    expect(videos).toHaveLength(1);
    expect(videos[0]).toHaveAttribute('src', videoUrl);
    const fileLink = screen.getByRole('link', {name: 'video_1.mp4'});
    expect(fileLink).toHaveAttribute('href', videoUrl);
    // Opens the file itself instead of routing inside the app.
    expect(fileLink).toHaveAttribute('target', '_blank');
    expect(screen.getByRole('link', {name: 'docs'})).toBeInTheDocument();
  });

  it('links other uploaded files as downloads without a player', async () => {
    const fileUrl = '/api/0/organizations/org-slug/issues/1341/comment-attachments/6/';
    const fileGroup = GroupFixture({
      id: '1341',
      activity: [
        {
          type: GroupActivityType.NOTE,
          id: 'note-1',
          commentId: 'note-1',
          data: {text: `[trace.zip](${fileUrl})`},
          dateCreated: tenMinutesAgo(),
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={fileGroup} project={fileGroup.project}>
        <ActivitySection group={fileGroup} />
      </GroupDataContextProvider>
    );

    const fileLink = await screen.findByRole('link', {name: 'trace.zip'});
    expect(fileLink).toHaveAttribute('href', fileUrl);
    expect(fileLink).toHaveAttribute('target', '_blank');
    expect(screen.queryByTestId('note-video')).not.toBeInTheDocument();
  });

  it('loads comment videos from the region host', async () => {
    const originalFeatures = ConfigStore.get('features');
    const originalLinks = ConfigStore.get('links');
    ConfigStore.set('features', new Set(['system:multi-region']));
    ConfigStore.set('links', {...originalLinks, regionUrl: 'https://us.sentry.io'});
    const videoUrl = '/api/0/organizations/org-slug/issues/1340/comment-attachments/5/';
    const regionGroup = GroupFixture({
      id: '1340',
      activity: [
        {
          type: GroupActivityType.NOTE,
          id: 'note-1',
          commentId: 'note-1',
          data: {text: `[video_1.mp4](${videoUrl})`},
          dateCreated: tenMinutesAgo(),
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={regionGroup} project={regionGroup.project}>
        <ActivitySection group={regionGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByTestId('note-video')).toHaveAttribute(
      'src',
      `https://us.sentry.io${videoUrl}`
    );
    expect(screen.getByRole('link', {name: 'video_1.mp4'})).toHaveAttribute(
      'href',
      `https://us.sentry.io${videoUrl}`
    );
    ConfigStore.set('features', originalFeatures);
    ConfigStore.set('links', originalLinks);
  });

  it('uploads a video and links it in the comment', async () => {
    const organization = OrganizationFixture({features: ['issue-comment-attachments']});
    const videoUrl = '/api/0/organizations/org-slug/issues/1337/comment-attachments/5/';
    const uploadMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1337/comment-attachments/',
      method: 'POST',
      statusCode: 201,
      body: {
        id: '5',
        name: 'video_1.mp4',
        size: 4,
        contentType: 'video/mp4',
        url: videoUrl,
      },
    });
    const postMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1337/comments/',
      method: 'POST',
      body: {
        id: 'note-4',
        commentId: 'note-4',
        user,
        type: 'note',
        data: {text: `[video_1.mp4](${videoUrl})`},
        dateCreated: '2024-10-31T00:00:00.000000Z',
      },
    });

    render(
      <GroupDataContextProvider group={group} project={group.project}>
        <ActivitySection group={group} />
      </GroupDataContextProvider>,
      {organization}
    );

    await userEvent.click(getCommentEditor());
    await userEvent.upload(
      screen.getByLabelText('Attachment file'),
      new File(['data'], 'video_1.mp4', {type: 'video/mp4'})
    );

    await waitFor(() => expect(uploadMock).toHaveBeenCalled());
    const submitButton = screen.getByRole('button', {name: 'Submit comment'});
    await waitFor(() => expect(submitButton).toBeEnabled());
    await userEvent.click(submitButton);

    expect(postMock).toHaveBeenCalledWith(
      '/organizations/org-slug/issues/1337/comments/',
      expect.objectContaining({
        method: 'POST',
        data: {text: `[video_1.mp4](${videoUrl})`, mentions: []},
      })
    );
  });

  it('uploads any file and links it in the comment', async () => {
    const organization = OrganizationFixture({features: ['issue-comment-attachments']});
    const fileUrl = '/api/0/organizations/org-slug/issues/1337/comment-attachments/6/';
    const uploadMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1337/comment-attachments/',
      method: 'POST',
      statusCode: 201,
      body: {
        id: '6',
        name: 'trace.zip',
        size: 4,
        contentType: 'application/octet-stream',
        url: fileUrl,
      },
    });
    const postMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1337/comments/',
      method: 'POST',
      body: {
        id: 'note-5',
        commentId: 'note-5',
        user,
        type: 'note',
        data: {text: `[trace.zip](${fileUrl})`},
        dateCreated: '2024-10-31T00:00:00.000000Z',
      },
    });

    render(
      <GroupDataContextProvider group={group} project={group.project}>
        <ActivitySection group={group} />
      </GroupDataContextProvider>,
      {organization}
    );

    await userEvent.click(getCommentEditor());
    const fileInput = screen.getByLabelText('Attachment file');
    expect(fileInput).not.toHaveAttribute('accept');
    await userEvent.upload(
      fileInput,
      new File(['data'], 'trace.zip', {type: 'application/zip'})
    );

    await waitFor(() => expect(uploadMock).toHaveBeenCalled());
    const submitButton = screen.getByRole('button', {name: 'Submit comment'});
    await waitFor(() => expect(submitButton).toBeEnabled());
    await userEvent.click(submitButton);

    expect(postMock).toHaveBeenCalledWith(
      '/organizations/org-slug/issues/1337/comments/',
      expect.objectContaining({
        method: 'POST',
        data: {text: `[trace.zip](${fileUrl})`, mentions: []},
      })
    );
  });

  it('shows why a video upload was rejected', async () => {
    jest.spyOn(toast, 'error');
    const organization = OrganizationFixture({features: ['issue-comment-attachments']});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1337/comment-attachments/',
      method: 'POST',
      statusCode: 413,
      body: {detail: 'File is too large. The maximum size is 100 MB.'},
    });

    render(
      <GroupDataContextProvider group={group} project={group.project}>
        <ActivitySection group={group} />
      </GroupDataContextProvider>,
      {organization}
    );

    await userEvent.click(getCommentEditor());
    await userEvent.upload(
      screen.getByLabelText('Attachment file'),
      new File(['data'], 'big.mp4', {type: 'video/mp4'})
    );

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        'File is too large. The maximum size is 100 MB.'
      )
    );
    expect(screen.getByRole('button', {name: 'Submit comment'})).toBeDisabled();
  });

  it('hides the video attach button without the feature', async () => {
    render(
      <GroupDataContextProvider group={group} project={group.project}>
        <ActivitySection group={group} />
      </GroupDataContextProvider>
    );

    await userEvent.click(getCommentEditor());

    expect(screen.getByRole('button', {name: 'Submit comment'})).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Attach file'})).not.toBeInTheDocument();
  });

  it('renders activity actor markers', async () => {
    const activityGroup = GroupFixture({
      id: '1338',
      activity: [
        {
          type: GroupActivityType.NOTE,
          id: 'note-1',
          commentId: 'note-1',
          data: {text: 'User note'},
          dateCreated: '2020-01-01T00:00:00',
          user,
        },
        {
          type: GroupActivityType.SET_RESOLVED,
          id: 'resolved-1',
          data: {},
          dateCreated: '2020-01-02T00:00:00',
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText('User note')).toBeInTheDocument();
    expect(screen.getByText(`${user.name} commented`)).toBeInTheDocument();
    expect(screen.getByTestId('user-activity-actor')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Comment Actions'})).toBeInTheDocument();
  });

  it('renders activity sources', async () => {
    const activityGroup = GroupFixture({
      id: '1338',
      activity: [
        {
          type: GroupActivityType.NOTE,
          id: 'note-1',
          commentId: 'note-1',
          data: {text: 'User note'},
          dateCreated: '2020-01-01T00:00:00',
          source: 'mcp:claude',
          user,
        },
        {
          type: GroupActivityType.SET_RESOLVED,
          id: 'resolved-1',
          data: {},
          dateCreated: '2020-01-02T00:00:00',
          source: 'sentry-cli',
          user,
        },
        {
          type: GroupActivityType.SET_UNRESOLVED,
          id: 'unresolved-1',
          data: {},
          dateCreated: '2020-01-03T00:00:00',
          source: 'api',
          user: null,
        },
        {
          type: GroupActivityType.SET_PUBLIC,
          id: 'public-1',
          data: {},
          dateCreated: '2020-01-04T00:00:00',
          source: 'web',
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText('User note')).toBeInTheDocument();
    expect(screen.getByRole('img', {name: 'Claude via MCP'})).toBeInTheDocument();
    expect(screen.getByRole('img', {name: 'via Sentry CLI'})).toBeInTheDocument();
    expect(screen.getByRole('img', {name: 'via API'})).toBeInTheDocument();
    expect(screen.getAllByTestId('user-activity-actor')).toHaveLength(3);
    expect(screen.queryByText(/^via /)).not.toBeInTheDocument();

    await userEvent.hover(screen.getByRole('img', {name: 'Claude via MCP'}));
    expect(await screen.findByText('Claude via MCP')).toBeInTheDocument();
    expect(screen.getByText(`${user.name} (${user.email})`)).toBeInTheDocument();
  });

  it('renders messaging integration activity sources', async () => {
    const activityGroup = GroupFixture({
      id: '1338',
      activity: [
        {
          type: GroupActivityType.SET_RESOLVED,
          id: 'resolved-1',
          data: {},
          dateCreated: '2020-01-01T00:00:00',
          source: 'slack',
          user,
        },
        {
          type: GroupActivityType.SET_IGNORED,
          id: 'ignored-1',
          data: {},
          dateCreated: '2020-01-02T00:00:00',
          source: 'discord',
          user,
        },
        {
          type: GroupActivityType.SET_UNRESOLVED,
          id: 'unresolved-1',
          data: {},
          dateCreated: '2020-01-03T00:00:00',
          source: 'msteams',
          user,
        },
        {
          type: GroupActivityType.SET_RESOLVED,
          id: 'resolved-2',
          data: {},
          dateCreated: '2020-01-04T00:00:00',
          source: 'seer:slack',
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByRole('img', {name: 'via Slack'})).toBeInTheDocument();
    expect(screen.getByRole('img', {name: 'via Discord'})).toBeInTheDocument();
    expect(screen.getByRole('img', {name: 'via Microsoft Teams'})).toBeInTheDocument();
    expect(screen.getByRole('img', {name: 'Seer via Slack'})).toBeInTheDocument();
    expect(screen.getAllByTestId('user-activity-actor')).toHaveLength(4);

    await userEvent.hover(screen.getByRole('img', {name: 'via Slack'}));
    expect(await screen.findByText('via Slack')).toBeInTheDocument();
    expect(screen.getByText(`${user.name} (${user.email})`)).toBeInTheDocument();
  });

  it('renders Seer as the actor for Slack-sourced Seer activity without a user', async () => {
    const activityGroup = GroupFixture({
      id: '1338',
      activity: [
        {
          type: GroupActivityType.SEER_RCA_STARTED,
          id: 'seer-rca-1',
          data: {},
          dateCreated: '2020-01-01T00:00:00',
          source: 'slack',
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByRole('img', {name: 'Seer activity'})).toBeInTheDocument();
    expect(screen.queryByRole('img', {name: 'via Slack'})).not.toBeInTheDocument();
  });

  it('renders provider-specific icon for create issue in activity line items', async () => {
    const createIssueGroup = GroupFixture({
      id: '1345',
      activity: [
        {
          type: GroupActivityType.CREATE_ISSUE,
          id: 'create-issue-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            provider: 'GitHub',
            location: 'https://github.com/org/repo/issues/1',
            title: 'Test Issue',
          },
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider
        group={createIssueGroup}
        project={createIssueGroup.project}
      >
        <ActivitySection group={createIssueGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText('Test Issue')).toBeInTheDocument();
    expect(screen.queryByTestId('icon-add')).not.toBeInTheDocument();
  });

  it('renders create issue title based on whether the external issue is new', async () => {
    const createIssueGroup = GroupFixture({
      id: '1346',
      activity: [
        {
          type: GroupActivityType.CREATE_ISSUE,
          id: 'create-issue-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            provider: 'GitHub',
            location: 'https://github.com/org/repo/issues/1',
            title: 'Created external issue',
            new: true,
          },
          user,
        },
        {
          type: GroupActivityType.CREATE_ISSUE,
          id: 'link-issue-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            provider: 'GitHub',
            location: 'https://github.com/org/repo/issues/2',
            title: 'Linked external issue',
            new: false,
          },
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider
        group={createIssueGroup}
        project={createIssueGroup.project}
      >
        <ActivitySection group={createIssueGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText('Created GitHub issue')).toBeInTheDocument();
    expect(screen.getByText('Created external issue')).toBeInTheDocument();
    expect(screen.getByText('Linked GitHub issue')).toBeInTheDocument();
    expect(screen.getByText('Linked external issue')).toBeInTheDocument();
  });

  it('renders team assignment in activity line items when team id matches the actor id', async () => {
    const assigningUser = UserFixture({id: '1', name: 'Taylor'});
    const team = TeamFixture({id: assigningUser.id, slug: 'frontend'});
    const teamRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/teams/',
      body: [team],
    });
    const memberRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/members/',
      body: [],
    });
    TeamStore.loadInitialData([team]);

    const assignedGroup = GroupFixture({
      id: '1347',
      activity: [
        {
          type: GroupActivityType.ASSIGNED,
          id: 'team-assignment-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {assignee: team.id, assigneeType: 'team'},
          user: assigningUser,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={assignedGroup} project={assignedGroup.project}>
        <ActivitySection group={assignedGroup} />
      </GroupDataContextProvider>
    );

    const timeline = await screen.findByTestId('activity-timeline');
    expect(timeline).toHaveTextContent('Assigned');
    expect(timeline).toHaveTextContent('#frontend');
    expect(teamRequest).not.toHaveBeenCalled();
    expect(memberRequest).not.toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({query: {query: `user.id:${team.id}`}})
    );
  });

  it('loads an assigned team missing from the team store', async () => {
    const team = TeamFixture({
      id: '123',
      slug: 'backend',
      avatar: {
        avatarType: 'upload',
        avatarUrl: 'https://example.com/team-avatar.jpg',
        avatarUuid: '123',
      },
    });
    const teamRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/teams/',
      body: [team],
    });
    TeamStore.loadInitialData([]);

    const assignedGroup = GroupFixture({
      id: '1347',
      activity: [
        {
          type: GroupActivityType.ASSIGNED,
          id: 'team-assignment-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {assignee: team.id, assigneeName: team.name, assigneeType: 'team'},
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={assignedGroup} project={assignedGroup.project}>
        <ActivitySection group={assignedGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByRole('img', {name: 'backend'})).toHaveAttribute(
      'src',
      'https://example.com/team-avatar.jpg?s=120'
    );
    expect(teamRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({query: {query: 'id:123'}})
    );
  });

  it('renders the stored name for a deleted team assignment', async () => {
    MockApiClient.addMockResponse({url: '/organizations/org-slug/teams/', body: []});
    TeamStore.loadInitialData([]);

    const assignedGroup = GroupFixture({
      id: '1347',
      activity: [
        {
          type: GroupActivityType.ASSIGNED,
          id: 'deleted-team-assignment',
          dateCreated: '2020-01-01T00:00:00',
          data: {assignee: '123', assigneeName: 'frontend', assigneeType: 'team'},
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={assignedGroup} project={assignedGroup.project}>
        <ActivitySection group={assignedGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText('#frontend (deleted)')).toBeInTheDocument();
  });

  it('hydrates the assigned user avatar from the member list', async () => {
    const assignedUser = UserFixture({
      id: '123',
      name: 'David Cramer',
      avatar: {
        avatarType: 'upload',
        avatarUrl: 'https://example.com/avatar.jpg',
        avatarUuid: '123',
      },
    });
    const memberRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/members/',
      body: [{user: assignedUser}],
    });
    const teamRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/teams/',
      body: [],
    });
    const assignedGroup = GroupFixture({
      id: '1347',
      activity: [
        {
          type: GroupActivityType.ASSIGNED,
          id: 'user-assignment-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            assignee: assignedUser.id,
            assigneeType: 'user',
            assigneeName: assignedUser.name,
          },
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={assignedGroup} project={assignedGroup.project}>
        <ActivitySection group={assignedGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByRole('img', {name: 'David Cramer'})).toHaveAttribute(
      'src',
      'https://example.com/avatar.jpg?s=120'
    );
    expect(memberRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({query: {query: 'user.id:123'}})
    );
    expect(teamRequest).not.toHaveBeenCalled();
  });

  it('renders the stored name for a deleted user assignment', async () => {
    MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});

    const assignedGroup = GroupFixture({
      id: '1347',
      activity: [
        {
          type: GroupActivityType.ASSIGNED,
          id: 'deleted-user-assignment',
          dateCreated: '2020-01-01T00:00:00',
          data: {assignee: '123', assigneeName: 'David Cramer', assigneeType: 'user'},
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={assignedGroup} project={assignedGroup.project}>
        <ActivitySection group={assignedGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText('David Cramer (deleted)')).toBeInTheDocument();
  });

  it('shows ownership assignment rules in an info tooltip', async () => {
    const rule = 'path:src/** #frontend';
    const assignedGroup = GroupFixture({
      id: '1347',
      activity: [
        {
          type: GroupActivityType.ASSIGNED,
          id: 'ownership-assignment-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            assignee: '123',
            assigneeName: 'David Cramer',
            assigneeType: 'user',
            integration: 'projectOwnership',
            rule,
          },
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={assignedGroup} project={assignedGroup.project}>
        <ActivitySection group={assignedGroup} />
      </GroupDataContextProvider>
    );

    expect(screen.getByText('Assigned')).toBeInTheDocument();
    expect(screen.getByText('David Cramer')).toBeInTheDocument();
    expect(screen.getByText('Ownership Rule')).toBeInTheDocument();

    await userEvent.hover(screen.getByText('Ownership Rule'));
    expect(await screen.findByText(rule)).toBeInTheDocument();
  });

  it('renders auto-resolved activity age as an inactivity duration', async () => {
    const autoResolvedGroup = GroupFixture({
      id: '1347',
      activity: [
        {
          type: GroupActivityType.SET_RESOLVED_BY_AGE,
          id: 'set-resolved-by-age-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {age: 504},
          user: null,
        },
        {
          type: GroupActivityType.SET_RESOLVED_BY_AGE,
          id: 'set-resolved-by-age-2',
          dateCreated: '2020-01-02T00:00:00',
          data: {age: 11},
          user: null,
        },
        {
          type: GroupActivityType.SET_RESOLVED_BY_AGE,
          id: 'set-resolved-by-age-3',
          dateCreated: '2020-01-03T00:00:00',
          data: {age: 30},
          user: null,
        },
        {
          type: GroupActivityType.SET_RESOLVED_BY_AGE,
          id: 'set-resolved-by-age-4',
          dateCreated: '2020-01-04T00:00:00',
          data: {age: '48'},
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider
        group={autoResolvedGroup}
        project={autoResolvedGroup.project}
      >
        <ActivitySection group={autoResolvedGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText(/after 21 days of inactivity/)).toBeInTheDocument();
    expect(screen.getByText(/after 11 hours of inactivity/)).toBeInTheDocument();
    expect(screen.getByText(/after 30 hours of inactivity/)).toBeInTheDocument();
    expect(screen.getByText(/after 2 days of inactivity/)).toBeInTheDocument();
  });

  function makeFlappingGroup(id: string) {
    return GroupFixture({
      id,
      activity: [
        {
          type: GroupActivityType.SET_REGRESSION,
          id: `${id}-regressed-2`,
          dateCreated: '2020-01-01T06:00:00Z',
          data: {},
        },
        {
          type: GroupActivityType.SET_RESOLVED,
          id: `${id}-resolved-2`,
          dateCreated: '2020-01-01T05:00:00Z',
          data: {},
        },
        {
          type: GroupActivityType.SET_REGRESSION,
          id: `${id}-regressed-1`,
          dateCreated: '2020-01-01T04:00:00Z',
          data: {},
        },
        {
          type: GroupActivityType.SET_RESOLVED,
          id: `${id}-resolved-1`,
          dateCreated: '2020-01-01T03:00:00Z',
          data: {},
        },
      ],
      project,
    });
  }

  it('expands and collapses a status-flapping rollup', async () => {
    const flappingGroup = makeFlappingGroup('1348');

    render(
      <GroupDataContextProvider group={flappingGroup} project={flappingGroup.project}>
        <ActivitySection group={flappingGroup} variant="standalone" />
      </GroupDataContextProvider>
    );

    expect(screen.getAllByText('Regressed')).toHaveLength(1);
    expect(screen.getAllByText('Resolved')).toHaveLength(1);
    expect(screen.getAllByRole('img', {name: 'Activity update'})).toHaveLength(3);

    await userEvent.click(screen.getByRole('button', {name: 'Show 2 more'}));

    expect(screen.queryByRole('button', {name: 'Show 2 more'})).not.toBeInTheDocument();
    expect(screen.getAllByText('Regressed')).toHaveLength(2);
    expect(screen.getAllByText('Resolved')).toHaveLength(2);

    await userEvent.click(screen.getByRole('button', {name: 'Hide 2 events'}));

    expect(screen.getByRole('button', {name: 'Show 2 more'})).toBeInTheDocument();
    expect(screen.getAllByText('Regressed')).toHaveLength(1);
    expect(screen.getAllByText('Resolved')).toHaveLength(1);
  });

  it('uses displayed rows, not rolled-up events, to decide when to collapse the sidebar', () => {
    const flappingGroup = makeFlappingGroup('1350');

    render(
      <GroupDataContextProvider group={flappingGroup} project={flappingGroup.project}>
        <ActivitySection group={flappingGroup} />
      </GroupDataContextProvider>
    );

    expect(screen.getByRole('button', {name: 'Show 2 more'})).toBeInTheDocument();
    expect(screen.getByText('Expand')).toBeInTheDocument();
    expect(screen.queryByText('View 2 more')).not.toBeInTheDocument();
    expect(screen.getAllByText('Regressed')).toHaveLength(1);
    expect(screen.getAllByText('Resolved')).toHaveLength(1);
  });

  it('counts rolled-up events in the hidden sidebar activity count', async () => {
    const makeNote = (noteId: string, dateCreated: string): GroupActivity => ({
      type: GroupActivityType.NOTE,
      id: noteId,
      commentId: noteId,
      data: {text: noteId},
      dateCreated,
      user: UserFixture({id: '2'}),
    });
    const makeStatus = (
      type: GroupActivityType.SET_REGRESSION | GroupActivityType.SET_RESOLVED,
      statusId: string,
      dateCreated: string
    ): GroupActivity => ({type, id: statusId, dateCreated, data: {}}) as GroupActivity;

    const flappingGroup = GroupFixture({
      id: '1351',
      activity: [
        makeNote('newest-note', '2020-01-01T09:00:00Z'),
        makeStatus(
          GroupActivityType.SET_REGRESSION,
          'regressed-3',
          '2020-01-01T08:00:00Z'
        ),
        makeStatus(GroupActivityType.SET_RESOLVED, 'resolved-3', '2020-01-01T07:00:00Z'),
        makeStatus(
          GroupActivityType.SET_REGRESSION,
          'regressed-2',
          '2020-01-01T06:00:00Z'
        ),
        makeStatus(GroupActivityType.SET_RESOLVED, 'resolved-2', '2020-01-01T05:00:00Z'),
        makeStatus(
          GroupActivityType.SET_REGRESSION,
          'regressed-1',
          '2020-01-01T04:00:00Z'
        ),
        makeStatus(GroupActivityType.SET_RESOLVED, 'resolved-1', '2020-01-01T03:00:00Z'),
        makeNote('oldest-note', '2020-01-01T02:00:00Z'),
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={flappingGroup} project={flappingGroup.project}>
        <ActivitySection group={flappingGroup} />
      </GroupDataContextProvider>
    );

    // The rollup (4 events) and the oldest note are hidden behind the sidebar link.
    expect(await screen.findByText('View 5 more')).toBeInTheDocument();
    expect(screen.queryByText('oldest-note')).not.toBeInTheDocument();
  });

  it('renders note and allows for edit', async () => {
    jest.spyOn(toast, 'success');

    const note = ActivityFeedFixture({
      id: '123',
      commentId: '123',
      data: {text: 'Group Test'},
      user,
    });
    const resolution = ActivityFeedFixture({
      id: '987',
      type: GroupActivityType.SET_RESOLVED,
      data: {},
      user,
    });
    const onActivityChange = jest.fn();
    const editGroup = GroupFixture({id: '1123', activity: [note, resolution], project});
    const editMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1123/comments/123/',
      method: 'PUT',
      body: {...note, id: '987', data: {text: 'Group Test Updated'}},
    });

    render(
      <GroupDataContextProvider group={editGroup} project={editGroup.project}>
        <ActivitySection group={editGroup} onActivityChange={onActivityChange} />
      </GroupDataContextProvider>
    );
    expect(await screen.findByText('Group Test')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Comment Actions'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Edit'}));

    await userEvent.type(getCommentEditor('Edit comment'), ' Updated');
    await userEvent.click(screen.getByRole('button', {name: 'Cancel'}));

    expect(editMock).not.toHaveBeenCalled();

    expect(await screen.findByText('Group Test')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Comment Actions'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Edit'}));

    await userEvent.type(getCommentEditor('Edit comment'), ' Updated');
    await userEvent.click(screen.getByRole('button', {name: 'Save comment'}));

    await waitFor(() => expect(editMock).toHaveBeenCalledTimes(1));
    expect(toast.success).toHaveBeenCalledWith('Comment updated');
    expect(onActivityChange).toHaveBeenCalledWith([
      {...note, data: {text: 'Group Test Updated'}},
      resolution,
    ]);

    // Editor closes only after the update succeeds.
    await waitFor(() =>
      expect(screen.queryByRole('button', {name: 'Save comment'})).not.toBeInTheDocument()
    );
  });

  it('renders note from a sentry app', async () => {
    const newUser = UserFixture({name: 'sentry-app-proxy-user-abcd123'});
    const sentryApp = SentryAppFixture({
      name: 'Bug Bot',
      avatars: [
        {
          avatarType: 'upload',
          avatarUrl: 'https://example.com/avatar.png',
          avatarUuid: '1234567890',
          photoType: 'icon',
          color: true,
        },
      ],
    });
    const newGroup = GroupFixture({
      activity: [
        {
          type: GroupActivityType.NOTE,
          id: 'note-1',
          commentId: 'note-1',
          data: {text: 'This note came from my sentry app'},
          dateCreated: '2020-01-01T00:00:00',
          sentry_app: sentryApp,
          user: newUser,
        },
      ],
    });

    render(
      <GroupDataContextProvider group={newGroup} project={newGroup.project}>
        <ActivitySection group={newGroup} />
      </GroupDataContextProvider>
    );
    expect(
      await screen.findByText('This note came from my sentry app')
    ).toBeInTheDocument();
    expect(screen.getByTestId('upload-avatar')).toBeInTheDocument();
    expect(screen.getByText(`${sentryApp.name} commented`)).toBeInTheDocument();
    // We should not show the user, if a sentry app is attached
    expect(screen.queryByText(newUser.name)).not.toBeInTheDocument();
  });

  it('renders a sentry app as the source instead of the actor', async () => {
    const activityGroup = GroupFixture({
      id: 'sentry-app-activity',
      activity: [
        {
          type: GroupActivityType.SET_RESOLVED,
          id: 'resolved-by-sentry-app',
          data: {},
          dateCreated: '2020-01-01T00:00:00',
          sentry_app: SentryAppFixture({name: 'Linear'}),
          user: UserFixture({name: 'sentry-app-proxy-user-abcd123'}),
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByTestId('activity-timeline')).toHaveTextContent(
      'Resolved via Linear'
    );
    expect(screen.getByRole('img', {name: 'Activity update'})).toBeInTheDocument();
  });

  it('renders note but does not allow for deletion if written by someone else', async () => {
    const updatedActivityGroup = GroupFixture({
      id: '1338',
      activity: [
        {
          type: GroupActivityType.NOTE,
          id: 'note-1',
          commentId: 'note-1',
          data: {text: 'Test Note'},
          dateCreated: '2020-01-01T00:00:00',
          user: UserFixture({id: '2'}),
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider
        group={updatedActivityGroup}
        project={updatedActivityGroup.project}
      >
        <ActivitySection group={updatedActivityGroup} />
      </GroupDataContextProvider>
    );
    expect(await screen.findByText('Test Note')).toBeInTheDocument();

    expect(
      screen.queryByRole('button', {name: 'Comment Actions'})
    ).not.toBeInTheDocument();
  });

  it('collapses activity when there are more than 5 items', async () => {
    const activities: GroupActivity[] = Array.from({length: 7}, (_, index) => ({
      type: GroupActivityType.NOTE,
      id: `note-${index + 1}`,
      commentId: `note-${index + 1}`,
      data: {text: `Test Note ${index + 1}`},
      dateCreated: '2020-01-01T00:00:00',
      user: UserFixture({id: '2'}),
      project,
    }));

    const updatedActivityGroup = GroupFixture({
      id: '1338',
      activity: activities,
      project,
    });

    render(
      <GroupDataContextProvider
        group={updatedActivityGroup}
        project={updatedActivityGroup.project}
      >
        <ActivitySection group={updatedActivityGroup} />
      </GroupDataContextProvider>
    );
    expect(await screen.findByText('Test Note 1')).toBeInTheDocument();
    expect(await screen.findByText('Test Note 3')).toBeInTheDocument();
    expect(screen.queryByText('Test Note 7')).not.toBeInTheDocument();
    expect(await screen.findByText('View 4 more')).toBeInTheDocument();
  });

  it('shows an expand link when activity does not collapse', async () => {
    const activities: GroupActivity[] = Array.from({length: 3}, (_, index) => ({
      type: GroupActivityType.NOTE,
      id: `note-${index + 1}`,
      commentId: `note-${index + 1}`,
      data: {text: `Test Note ${index + 1}`},
      dateCreated: '2020-01-01T00:00:00',
      user: UserFixture({id: '2'}),
      project,
    }));

    const updatedActivityGroup = GroupFixture({
      id: '1338',
      activity: activities,
      project,
    });

    render(
      <GroupDataContextProvider
        group={updatedActivityGroup}
        project={updatedActivityGroup.project}
      >
        <ActivitySection group={updatedActivityGroup} />
      </GroupDataContextProvider>
    );

    for (const activity of activities) {
      expect(
        await screen.findByText((activity.data as {text: string}).text)
      ).toBeInTheDocument();
    }

    expect(screen.getByRole('button', {name: 'View all activity'})).toHaveTextContent(
      'Expand'
    );
    expect(screen.queryByText(/View \d+ more/)).not.toBeInTheDocument();
  });

  it('fetches older comments outside the embedded activity window', async () => {
    const activities: GroupActivity[] = Array.from({length: 7}, (_, index) => ({
      type: GroupActivityType.NOTE,
      id: `note-${index + 1}`,
      commentId: `note-${index + 1}`,
      data: {text: `Test Note ${index + 1}`},
      dateCreated: tenMinutesAgo(),
      user: UserFixture({id: '2'}),
      project,
    }));
    const olderComment = ActivityFeedFixture({
      id: '987',
      commentId: '123',
      data: {text: 'Test Note 1'},
      dateCreated: tenMinutesAgo(),
      user,
    });
    activities[0] = olderComment;
    const embeddedActivities: GroupActivity[] = Array.from({length: 100}, (_, index) => ({
      type: GroupActivityType.SET_RESOLVED,
      id: `resolved-${index + 1}`,
      data: {},
      dateCreated: tenMinutesAgo(),
      user,
      project,
    }));

    const updatedActivityGroup = GroupFixture({
      id: '1338',
      activity: embeddedActivities,
      numComments: activities.length,
      project,
    });
    const commentsUrl = '/organizations/org-slug/issues/1338/comments/';
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1338/',
      body: updatedActivityGroup,
    });
    const commentsMock = MockApiClient.addMockResponse({
      url: commentsUrl,
      body: activities,
    });

    render(
      <GroupIdProvider groupId={updatedActivityGroup.id}>
        <ActivityDrawer />
      </GroupIdProvider>,
      {
        initialRouterConfig: {
          location: {
            pathname: `/organizations/org-slug/issues/${updatedActivityGroup.id}/`,
            query: {drawer: 'activity', filter: 'comments'},
          },
        },
      }
    );

    for (const activity of activities) {
      expect(
        await screen.findByText((activity.data as {text: string}).text)
      ).toBeInTheDocument();
    }

    expect(screen.queryByText('View 4 more')).not.toBeInTheDocument();
    expect(screen.getAllByText('10 minutes ago')).toHaveLength(7);
    expect(screen.queryByText('10m ago')).not.toBeInTheDocument();
    expect(commentsMock).toHaveBeenCalledTimes(1);

    const editedComment = {...olderComment, data: {text: 'Older comment updated'}};
    const editMock = MockApiClient.addMockResponse({
      url: `${commentsUrl}123/`,
      method: 'PUT',
      body: editedComment,
    });
    MockApiClient.addMockResponse({
      url: commentsUrl,
      body: [editedComment, ...activities.slice(1)],
    });
    await userEvent.click(screen.getByRole('button', {name: 'Comment Actions'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Edit'}));
    const editor = getCommentEditor('Edit comment');
    await userEvent.clear(editor);
    await userEvent.type(editor, 'Older comment updated');
    await userEvent.click(screen.getByRole('button', {name: 'Save comment'}));

    expect(await screen.findByText('Older comment updated')).toBeInTheDocument();
    expect(editMock).toHaveBeenCalledTimes(1);
  });

  it('filters comments correctly', async () => {
    const activities: GroupActivity[] = Array.from({length: 3}, (_, index) => ({
      type: GroupActivityType.NOTE,
      id: `note-${index + 1}`,
      commentId: `note-${index + 1}`,
      data: {text: `Test Note ${index + 1}`},
      dateCreated: '2020-01-01T00:00:00',
      user: UserFixture({id: '2'}),
      project,
    }));

    activities.push({
      type: GroupActivityType.SET_RESOLVED,
      id: 'resolved-1',
      data: {text: 'Resolved'},
      dateCreated: '2020-01-01T00:00:00',
      user,
    });

    const updatedActivityGroup = GroupFixture({
      id: '1338',
      activity: activities,
      numComments: 3,
      project,
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1338/',
      body: updatedActivityGroup,
    });
    const commentsMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1338/comments/',
      body: activities.filter(activity => activity.type === GroupActivityType.NOTE),
    });

    render(
      <GroupIdProvider groupId={updatedActivityGroup.id}>
        <ActivityDrawer />
      </GroupIdProvider>,
      {
        initialRouterConfig: {
          location: {
            pathname: `/organizations/org-slug/issues/${updatedActivityGroup.id}/`,
            query: {drawer: 'activity', filter: 'comments'},
          },
        },
      }
    );

    for (const activity of activities) {
      if (activity.type === GroupActivityType.SET_RESOLVED) {
        expect(screen.queryByText('Resolved')).not.toBeInTheDocument();
      } else {
        expect(
          await screen.findByText((activity.data as {text: string}).text)
        ).toBeInTheDocument();
      }
    }
    expect(commentsMock).not.toHaveBeenCalled();
  });

  it.each<{
    activity: GroupActivity;
    expectedCopy: Array<RegExp | string>;
    name: string;
    expectedMarker?: string;
  }>([
    {
      name: 'automatic ongoing',
      activity: {
        type: GroupActivityType.AUTO_SET_ONGOING,
        id: 'auto-ongoing-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {after_days: 7},
      } satisfies GroupActivity,
      expectedCopy: ['Became ongoing', 'after 7 days'],
    },
    {
      name: 'priority changed after becoming ongoing',
      activity: {
        type: GroupActivityType.SET_PRIORITY,
        id: 'priority-ongoing-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {priority: PriorityLevel.MEDIUM, reason: 'ongoing'},
      } satisfies GroupActivity,
      expectedCopy: ['Priority set', 'Med', /after becoming ongoing/],
    },
    {
      name: 'priority changed after escalating',
      activity: {
        type: GroupActivityType.SET_PRIORITY,
        id: 'priority-escalating-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {priority: PriorityLevel.HIGH, reason: 'escalating'},
      } satisfies GroupActivity,
      expectedCopy: ['Priority set', 'High', /when it escalated/],
    },
    {
      name: 'forecast escalation',
      activity: {
        type: GroupActivityType.SET_ESCALATING,
        id: 'escalating-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {forecast: 4470},
      } satisfies GroupActivity,
      expectedCopy: ['Escalated', 'after more than 4470 events in an hour'],
    },
    {
      name: 'archive expiration escalation',
      activity: {
        type: GroupActivityType.SET_ESCALATING,
        id: 'escalating-expired-archive-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {
          expired_snooze: {
            count: 50,
            until: null,
            user_count: null,
            user_window: null,
            window: 10,
          },
        },
      } satisfies GroupActivity,
      expectedCopy: ['Escalated', /after reaching 50 events within/, '10 minutes'],
    },
    {
      name: 'event threshold archive',
      activity: {
        type: GroupActivityType.SET_IGNORED,
        id: 'archived-event-threshold-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {ignoreCount: 50, ignoreWindow: 10},
      } satisfies GroupActivity,
      expectedCopy: ['Archived', /until 50 events occur within/, '10 minutes'],
    },
    {
      name: 'next release resolution',
      activity: {
        type: GroupActivityType.SET_RESOLVED_IN_RELEASE,
        id: 'resolved-in-next-release-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {current_release_version: 'frontend@1.0.0'},
        user,
      } satisfies GroupActivity,
      expectedCopy: ['Resolved', /starting with a release after/, '1.0.0'],
    },
    {
      name: 'SemVer regression',
      activity: {
        type: GroupActivityType.SET_REGRESSION,
        id: 'regressed-release-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {
          version: 'frontend@1.1.0',
          resolved_in_version: 'frontend@1.0.0',
          follows_semver: true,
        },
      } satisfies GroupActivity,
      expectedCopy: ['Regressed', /compared with/, /based on SemVer/],
    },
    {
      name: 'Seer pull request creation',
      activity: {
        type: GroupActivityType.SEER_PR_CREATED,
        id: 'seer-pr-created-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {
          pull_requests: [
            {
              provider: 'github',
              pull_request: {
                pr_number: 42,
                pr_url: 'https://github.com/org/repo/pull/42',
              },
              repo_name: 'org/repo',
            },
          ],
        },
      } satisfies GroupActivity,
      expectedCopy: [/Pull request.*created/, '#42', 'on GitHub'],
    },
    {
      name: 'Seer pull request update',
      activity: {
        type: GroupActivityType.SEER_ITERATION_COMPLETED,
        id: 'seer-pr-updated-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {
          pull_requests: [
            {
              provider: 'github',
              pull_request: {
                pr_number: 42,
                pr_url: 'https://github.com/org/repo/pull/42',
              },
              repo_name: 'org/repo',
            },
          ],
        },
      } satisfies GroupActivity,
      expectedCopy: [/Pull request.*updated/, '#42', 'on GitHub'],
    },
    {
      name: 'Autofix trigger',
      activity: {
        type: GroupActivityType.TRIGGER_AUTOFIX,
        id: 'autofix-trigger-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {},
      } satisfies GroupActivity,
      expectedCopy: ['Autofix triggered'],
      expectedMarker: 'Seer activity',
    },
  ])('renders $name activity copy', async ({activity, expectedCopy, expectedMarker}) => {
    const activityGroup = GroupFixture({id: '1339', activity: [activity], project});

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} variant="standalone" />
      </GroupDataContextProvider>
    );

    for (const copy of expectedCopy) {
      expect(await screen.findByText(copy)).toBeInTheDocument();
    }
    if (expectedMarker) {
      expect(screen.getByRole('img', {name: expectedMarker})).toBeInTheDocument();
    }
  });

  it('renders reprocessed events as a linked activity update', () => {
    const activityGroup = GroupFixture({
      id: '1339',
      activity: [
        {
          type: GroupActivityType.REPROCESS,
          id: 'reprocessed-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {eventCount: 4, newGroupId: 2, oldGroupId: 1},
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} variant="standalone" />
      </GroupDataContextProvider>
    );

    expect(screen.getByText('Reprocessed')).toBeInTheDocument();
    expect(screen.getByRole('link', {name: '4 new events'})).toBeInTheDocument();
    expect(screen.getByRole('img', {name: 'Activity update'})).toBeInTheDocument();
  });

  it('renders unlink events with provider details and available links', async () => {
    const captureMessage = jest.spyOn(Sentry, 'captureMessage');
    const unlinkGroup = GroupFixture({
      project,
      activity: [
        ActivityFeedFixture({
          id: '1',
          type: GroupActivityType.UNLINK_EXTERNAL_ISSUE,
          data: {provider: 'github', external_issue_key: 'org/repo#42'},
        }),
        ActivityFeedFixture({
          id: '2',
          type: GroupActivityType.UNLINK_EXTERNAL_ISSUE,
          data: {provider: 'jira_server', external_issue_key: 'APP-7'},
        }),
        ActivityFeedFixture({
          id: '3',
          type: GroupActivityType.UNLINK_EXTERNAL_ISSUE,
          data: {provider: 'example', external_issue_key: 'EX-1'},
        }),
        ActivityFeedFixture({
          id: '4',
          type: GroupActivityType.UNLINK_PLATFORM_EXTERNAL_ISSUE,
          data: {
            service_type: 'linear',
            display_name: 'APP-42',
            web_url: 'https://linear.app/example/issue/APP-42',
          },
        }),
      ],
    });

    render(
      <GroupDataContextProvider group={unlinkGroup} project={project}>
        <ActivitySection group={unlinkGroup} />
      </GroupDataContextProvider>
    );

    const timeline = await screen.findByTestId('activity-timeline');
    expect(timeline).toHaveTextContent('Unlinked GitHub issue org/repo#42');
    expect(timeline).toHaveTextContent('Unlinked Jira Server issue APP-7');
    expect(timeline).toHaveTextContent('Unlinked external issue EX-1');
    expect(timeline).toHaveTextContent('Unlinked external issue APP-42');
    expect(screen.getByRole('link', {name: 'APP-42'})).toHaveAttribute(
      'href',
      'https://linear.app/example/issue/APP-42'
    );
    expect(captureMessage).not.toHaveBeenCalled();
  });

  it.each([
    {actor: 'user', user: UserFixture({name: 'Jane Doe'}), sentry_app: undefined},
    {actor: 'app', user: null, sentry_app: SentryAppFixture({name: 'Issue Bot'})},
    {actor: 'system or deleted app', user: null, sentry_app: undefined},
  ])(
    'renders unlink by $actor without a stored URL',
    async ({user: actor, sentry_app}) => {
      const captureMessage = jest.spyOn(Sentry, 'captureMessage');
      const unlinkGroup = GroupFixture({
        project,
        activity: [
          ActivityFeedFixture({
            type: GroupActivityType.UNLINK_PLATFORM_EXTERNAL_ISSUE,
            user: actor,
            sentry_app,
            source: 'api',
            data: {service_type: 'example', display_name: 'APP-99', web_url: ''},
          }),
        ],
      });

      render(
        <GroupDataContextProvider group={unlinkGroup} project={project}>
          <ActivitySection group={unlinkGroup} />
        </GroupDataContextProvider>
      );

      expect(await screen.findByTestId('activity-timeline')).toHaveTextContent(
        `Unlinked external issue APP-99${sentry_app ? ' via Issue Bot' : ''}`
      );
      expect(screen.queryByRole('link', {name: 'APP-99'})).not.toBeInTheDocument();
      expect(captureMessage).not.toHaveBeenCalled();
    }
  );

  it.each([
    {
      name: 'deleted attachments',
      activity: {
        type: GroupActivityType.DELETED_ATTACHMENT,
        id: 'deleted-attachment-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {},
      } satisfies GroupActivity,
      copy: 'Deleted an attachment',
    },
    {
      name: 'reviewed issues',
      activity: {
        type: GroupActivityType.MARK_REVIEWED,
        id: 'reviewed-1',
        dateCreated: '2020-01-01T00:00:00',
        data: {},
      } satisfies GroupActivity,
      copy: 'Reviewed',
    },
  ])('renders $name as general activity updates', ({activity, copy}) => {
    const activityGroup = GroupFixture({id: '1339', activity: [activity], project});

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} variant="standalone" />
      </GroupDataContextProvider>
    );

    expect(screen.getByText(copy)).toBeInTheDocument();
    expect(screen.getByRole('img', {name: 'Activity update'})).toBeInTheDocument();
  });

  it('renders resolved in release with integration', async () => {
    const resolvedGroup = GroupFixture({
      id: '1339',
      activity: [
        {
          type: GroupActivityType.SET_RESOLVED_IN_RELEASE,
          id: 'resolved-in-release-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            version: 'frontend@1.0.0',
            integration_id: 408,
            provider: 'Jira Server',
            provider_key: 'jira_server',
          },
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={resolvedGroup} project={resolvedGroup.project}>
        <ActivitySection group={resolvedGroup} />
      </GroupDataContextProvider>
    );
    expect(await screen.findByTestId('activity-timeline')).toHaveTextContent(
      'Resolved in 1.0.0 via Jira Server'
    );
    expect(screen.getByRole('link', {name: '1.0.0'})).toBeInTheDocument();
    const integrationLink = screen.getByRole('link', {name: 'Jira Server'});
    expect(within(integrationLink).getByRole('img')).toBeInTheDocument();
  });

  it('renders resolved in release without integration', async () => {
    const resolvedGroup = GroupFixture({
      id: '1340',
      activity: [
        {
          type: GroupActivityType.SET_RESOLVED_IN_RELEASE,
          id: 'resolved-in-release-2',
          dateCreated: '2020-01-01T00:00:00',
          data: {version: 'frontend@1.0.0'},
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={resolvedGroup} project={resolvedGroup.project}>
        <ActivitySection group={resolvedGroup} />
      </GroupDataContextProvider>
    );
    expect(await screen.findByText('Resolved')).toBeInTheDocument();
    expect(screen.getByRole('link', {name: '1.0.0'})).toBeInTheDocument();
  });

  it('prefers the pull request for resolved release activity line items', async () => {
    const repository = RepositoryFixture({
      name: 'example/repository',
      provider: {id: 'integrations:github', name: 'GitHub'},
      url: 'https://github.com/example/repository',
    });
    const pullRequest = PullRequestFixture({
      id: '1234',
      externalUrl: 'https://github.com/example/repository/pull/1234',
      repository,
    });
    const resolvedGroup = GroupFixture({
      id: 'resolved-release-line-item-with-pr',
      activity: [
        {
          type: GroupActivityType.SET_RESOLVED_IN_RELEASE,
          id: 'resolved-release-line-item-with-pr-activity',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            version: 'frontend@1.0.0',
            commit: CommitFixture({
              id: 'f7f395d14b2fe29a4e253bf1d3094d61e6ad4434',
              pullRequest,
              repository,
            }),
          },
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={resolvedGroup} project={resolvedGroup.project}>
        <ActivitySection group={resolvedGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByTestId('activity-timeline')).toHaveTextContent(
      'Resolved in 1.0.0 via #1234'
    );
    expect(screen.getByRole('link', {name: '#1234'})).toHaveAttribute(
      'href',
      pullRequest.externalUrl
    );
  });

  it('falls back to the commit for resolved release activity line items', async () => {
    const repository = RepositoryFixture({
      name: 'example/repository',
      provider: {id: 'integrations:github', name: 'GitHub'},
      url: 'https://github.com/example/repository',
    });
    const resolvedGroup = GroupFixture({
      id: 'resolved-release-line-item-with-commit',
      activity: [
        {
          type: GroupActivityType.SET_RESOLVED_IN_RELEASE,
          id: 'resolved-release-line-item-with-commit-activity',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            version: 'frontend@1.0.0',
            commit: CommitFixture({
              id: 'f7f395d14b2fe29a4e253bf1d3094d61e6ad4434',
              pullRequest: null,
              repository,
            }),
          },
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={resolvedGroup} project={resolvedGroup.project}>
        <ActivitySection group={resolvedGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByTestId('activity-timeline')).toHaveTextContent(
      'Resolved in 1.0.0 via f7f395d'
    );
    expect(screen.getByRole('link', {name: 'f7f395d'})).toHaveAttribute(
      'href',
      'https://github.com/example/repository/commit/f7f395d14b2fe29a4e253bf1d3094d61e6ad4434'
    );
  });

  it('renders referenced in commit activity', async () => {
    const referencedGroup = GroupFixture({
      id: '1341',
      activity: [
        {
          type: GroupActivityType.REFERENCED_IN_COMMIT,
          id: 'referenced-in-commit-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {commit: CommitFixture({id: 'f7f395d14b2fe29a4e253bf1d3094d61e6ad4434'})},
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={referencedGroup} project={referencedGroup.project}>
        <ActivitySection group={referencedGroup} />
      </GroupDataContextProvider>
    );
    expect(await screen.findByText('Referenced in')).toBeInTheDocument();
    expect(screen.getByText('f7f395d')).toBeInTheDocument();
  });

  it('links a referenced commit activity line item to its pull request', async () => {
    const repository = RepositoryFixture({
      name: 'example/repository',
      provider: {id: 'integrations:github', name: 'GitHub'},
      url: 'https://github.com/example/repository',
    });
    const pullRequest = PullRequestFixture({
      id: '1234',
      externalUrl: 'https://github.com/example/repository/pull/1234',
      repository,
    });
    const referencedGroup = GroupFixture({
      id: 'referenced-commit-line-item-with-pr',
      activity: [
        {
          type: GroupActivityType.REFERENCED_IN_COMMIT,
          id: 'referenced-commit-line-item-with-pr-activity',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            commit: CommitFixture({
              id: 'f7f395d14b2fe29a4e253bf1d3094d61e6ad4434',
              pullRequest,
              repository,
            }),
          },
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={referencedGroup} project={referencedGroup.project}>
        <ActivitySection group={referencedGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByTestId('activity-timeline')).toHaveTextContent(
      'Referenced in f7f395d on GitHub via #1234'
    );
    expect(screen.getByRole('link', {name: 'f7f395d'})).toBeInTheDocument();
    expect(screen.getByRole('link', {name: '#1234'})).toHaveAttribute(
      'href',
      pullRequest.externalUrl
    );
  });

  it('hides a referenced commit next to a merged activity', async () => {
    const repository = RepositoryFixture({id: 'repository-1'});
    const pullRequest = PullRequestFixture({id: '1234', repository});

    const activityGroup = GroupFixture({
      activity: [
        {
          type: GroupActivityType.PULL_REQUEST_MERGED,
          id: 'pull-request-merged',
          dateCreated: '2020-01-01T00:01:00',
          data: {pullRequest},
          user: null,
        },
        {
          type: GroupActivityType.REFERENCED_IN_COMMIT,
          id: 'referenced-in-commit',
          dateCreated: '2020-01-01T00:00:00',
          data: {commit: CommitFixture({pullRequest, repository})},
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByTestId('activity-timeline')).toHaveTextContent('#1234');
    expect(screen.queryByText('f7f395d')).not.toBeInTheDocument();
  });

  it('hides the duplicate when the referenced commit comes before the merged activity', async () => {
    const repository = RepositoryFixture({id: 'repository-1'});
    const pullRequest = PullRequestFixture({id: '1234', repository});

    const activityGroup = GroupFixture({
      activity: [
        {
          type: GroupActivityType.REFERENCED_IN_COMMIT,
          id: 'referenced-in-commit',
          dateCreated: '2020-01-01T00:01:00',
          data: {commit: CommitFixture({pullRequest, repository})},
          user,
        },
        {
          type: GroupActivityType.PULL_REQUEST_MERGED,
          id: 'pull-request-merged',
          dateCreated: '2020-01-01T00:00:00',
          data: {pullRequest},
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByTestId('activity-timeline')).toHaveTextContent('#1234');
    expect(screen.queryByText('f7f395d')).not.toBeInTheDocument();
  });

  it('keeps a referenced commit next to a merged activity for a different pull request', async () => {
    const mergedPullRequest = PullRequestFixture({
      id: '1234',
      repository: RepositoryFixture({id: 'repository-1'}),
    });
    const referencedRepository = RepositoryFixture({id: 'repository-2'});
    const referencedPullRequest = PullRequestFixture({
      id: '1234',
      repository: referencedRepository,
    });

    const activityGroup = GroupFixture({
      activity: [
        {
          type: GroupActivityType.PULL_REQUEST_MERGED,
          id: 'pull-request-merged',
          dateCreated: '2020-01-01T00:01:00',
          data: {pullRequest: mergedPullRequest},
          user: null,
        },
        {
          type: GroupActivityType.REFERENCED_IN_COMMIT,
          id: 'referenced-in-commit',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            commit: CommitFixture({
              pullRequest: referencedPullRequest,
              repository: referencedRepository,
            }),
          },
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText('f7f395d')).toBeInTheDocument();
  });

  it('keeps a referenced commit when the merged activity is not adjacent', async () => {
    const repository = RepositoryFixture({id: 'repository-1'});
    const pullRequest = PullRequestFixture({repository});

    const activityGroup = GroupFixture({
      activity: [
        {
          type: GroupActivityType.PULL_REQUEST_MERGED,
          id: 'pull-request-merged',
          dateCreated: '2020-01-01T00:02:00',
          data: {pullRequest},
          user: null,
        },
        {
          type: GroupActivityType.NOTE,
          id: 'note-between-pull-request-activities',
          commentId: 'note-between-pull-request-activities',
          dateCreated: '2020-01-01T00:01:00',
          data: {text: 'An activity between the pull request activities'},
          user,
        },
        {
          type: GroupActivityType.REFERENCED_IN_COMMIT,
          id: 'referenced-in-commit',
          dateCreated: '2020-01-01T00:00:00',
          data: {commit: CommitFixture({pullRequest, repository})},
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
        <ActivitySection group={activityGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText('f7f395d')).toBeInTheDocument();
  });

  describe('adjacent Seer pull request activities', () => {
    const repository = RepositoryFixture({name: 'example/repository'});
    const pullRequest = PullRequestFixture({
      externalUrl: 'https://github.com/example/repository/pull/1234',
      repository,
    });
    const seerData = {
      run_id: 123,
      pull_requests: [
        {
          provider: 'github',
          repo_name: repository.name,
          pull_request: {pr_number: 1234, pr_url: pullRequest.externalUrl},
        },
      ],
    };
    const reference = ActivityFeedFixture({
      type: GroupActivityType.SET_RESOLVED_IN_PULL_REQUEST,
      id: 'referenced-in-pull-request',
      data: {pullRequest},
      user: null,
    });
    const ready = ActivityFeedFixture({
      type: GroupActivityType.SEER_PR_READY_FOR_REVIEW,
      id: 'seer-pull-request-ready',
      data: seerData,
      user: null,
    });
    const created = ActivityFeedFixture({
      type: GroupActivityType.SEER_PR_CREATED,
      id: 'seer-pull-request-created',
      data: seerData,
      user,
    });

    it('keeps one reference row and the creation actor with the reference on either side', async () => {
      const activityGroup = GroupFixture({
        activity: [reference, ready, created],
        project,
      });
      const {rerender} = render(
        <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
          <ActivitySection group={activityGroup} />
        </GroupDataContextProvider>
      );

      expect(await screen.findByText('Referenced in pull request')).toBeInTheDocument();
      expect(screen.getByTestId('user-activity-actor')).toBeInTheDocument();
      expect(screen.getAllByRole('link', {name: `#${pullRequest.id}`})).toHaveLength(1);
      expect(screen.queryByText(/ready for review/)).not.toBeInTheDocument();
      expect(screen.queryByText(/created/)).not.toBeInTheDocument();

      rerender(
        <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
          <ActivitySection
            group={activityGroup}
            activities={[ready, created, reference]}
          />
        </GroupDataContextProvider>
      );

      expect(screen.getByText('Referenced in pull request')).toBeInTheDocument();
      expect(screen.getByTestId('user-activity-actor')).toBeInTheDocument();
      expect(screen.getAllByRole('link', {name: `#${pullRequest.id}`})).toHaveLength(1);
      expect(screen.queryByText(/ready for review/)).not.toBeInTheDocument();
      expect(screen.queryByText(/created/)).not.toBeInTheDocument();
    });

    it('collapses creations on both sides, including one that references multiple PRs', async () => {
      const multiplePrs = ActivityFeedFixture({
        ...created,
        type: GroupActivityType.SEER_PR_CREATED,
        data: {
          ...seerData,
          pull_requests: [
            {
              provider: 'github',
              repo_name: 'example/other-repository',
              pull_request: {
                pr_number: 5678,
                pr_url: 'https://github.com/example/other-repository/pull/5678',
              },
            },
            ...seerData.pull_requests,
          ],
        },
      });
      const olderCreated = {...created, id: 'older-created', user: null};
      const activityGroup = GroupFixture({
        activity: [multiplePrs, reference, olderCreated],
        project,
      });
      render(
        <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
          <ActivitySection group={activityGroup} />
        </GroupDataContextProvider>
      );

      expect(await screen.findByText('Referenced in pull request')).toBeInTheDocument();
      expect(screen.getByRole('img', {name: 'Seer activity'})).toBeInTheDocument();
      expect(screen.getAllByRole('link', {name: `#${pullRequest.id}`})).toHaveLength(1);
      expect(screen.queryByText(/created/)).not.toBeInTheDocument();
    });

    it('uses ready attribution when creation is absent', async () => {
      const activityGroup = GroupFixture({activity: [ready, reference], project});
      render(
        <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
          <ActivitySection group={activityGroup} />
        </GroupDataContextProvider>
      );

      expect(await screen.findByText('Referenced in pull request')).toBeInTheDocument();
      expect(screen.getByRole('img', {name: 'Seer activity'})).toBeInTheDocument();
      expect(screen.getAllByRole('link', {name: `#${pullRequest.id}`})).toHaveLength(1);
      expect(screen.queryByText(/ready for review/)).not.toBeInTheDocument();
    });

    it('keeps creation when a reference is absent', async () => {
      const activityGroup = GroupFixture({activity: [ready, created], project});
      render(
        <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
          <ActivitySection group={activityGroup} />
        </GroupDataContextProvider>
      );

      expect(await screen.findByText(/created/)).toBeInTheDocument();
      expect(screen.getByTestId('user-activity-actor')).toBeInTheDocument();
      expect(screen.queryByText('Referenced in pull request')).not.toBeInTheDocument();
      expect(screen.queryByText(/ready for review/)).not.toBeInTheDocument();
    });

    it('keeps milestones separated by a comment or a different PR', async () => {
      const comment = ActivityFeedFixture({
        id: 'comment',
        type: GroupActivityType.NOTE,
        data: {text: 'Checking this fix'},
      });
      const otherReference = ActivityFeedFixture({
        ...reference,
        type: GroupActivityType.SET_RESOLVED_IN_PULL_REQUEST,
        id: 'other-reference',
        data: {
          pullRequest: {
            ...pullRequest,
            externalUrl: 'https://github.com/example/other-repository/pull/1234',
          },
        },
      });
      const activityGroup = GroupFixture({
        activity: [reference, comment, created, otherReference, ready],
        project,
      });
      MockApiClient.addMockResponse({
        url: `/organizations/org-slug/issues/${activityGroup.id}/pull-requests/`,
        body: {pullRequests: []},
      });
      render(
        <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
          <ActivitySection group={activityGroup} variant="standalone" />
        </GroupDataContextProvider>
      );

      expect(await screen.findByText('Checking this fix')).toBeInTheDocument();
      expect(screen.getAllByText('Referenced in pull request')).toHaveLength(2);
      expect(screen.getByText(/created/)).toBeInTheDocument();
      expect(screen.getByText(/ready for review/)).toBeInTheDocument();
    });

    it('keeps milestones separate when the intervening PR identity is missing', async () => {
      const unknownReady = ActivityFeedFixture({
        ...ready,
        type: GroupActivityType.SEER_PR_READY_FOR_REVIEW,
        data: {run_id: seerData.run_id},
      });
      const activityGroup = GroupFixture({
        activity: [reference, unknownReady, created],
        project,
      });
      render(
        <GroupDataContextProvider group={activityGroup} project={activityGroup.project}>
          <ActivitySection group={activityGroup} />
        </GroupDataContextProvider>
      );

      expect(await screen.findByText('Referenced in pull request')).toBeInTheDocument();
      expect(screen.getByText(/created/)).toBeInTheDocument();
      expect(screen.getByText('Pull request ready for review')).toBeInTheDocument();
    });
  });

  it('prefers commit repository details for resolved commit activity line items', async () => {
    const commitRepository = RepositoryFixture({
      name: 'getsentry/sentry',
      provider: {id: 'integrations:github', name: 'GitHub'},
      url: 'https://github.com/getsentry/sentry',
    });
    const pullRequestRepository = RepositoryFixture({
      name: 'getsentry/seer',
      provider: {id: 'integrations:gitlab', name: 'GitLab'},
      url: 'https://gitlab.com/getsentry/seer',
    });
    const resolvedCommitGroup = GroupFixture({
      id: '1352',
      activity: [
        {
          type: GroupActivityType.SET_RESOLVED_IN_COMMIT,
          id: 'resolved-commit-prefers-commit-repository',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            commit: CommitFixture({
              id: '90857de21d98deda68d51a17e1411048fd74fbc4',
              pullRequest: PullRequestFixture({repository: pullRequestRepository}),
              repository: commitRepository,
            }),
          },
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider
        group={resolvedCommitGroup}
        project={resolvedCommitGroup.project}
      >
        <ActivitySection group={resolvedCommitGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText('Resolved')).toBeInTheDocument();
    expect(screen.getByText(/on GitHub/)).toBeInTheDocument();
    expect(screen.queryByText(/GitLab/)).not.toBeInTheDocument();
    expect(screen.getByRole('link', {name: /90857de/})).toHaveAttribute(
      'href',
      'https://github.com/getsentry/sentry/commit/90857de21d98deda68d51a17e1411048fd74fbc4'
    );
  });

  it('uses pull request repository details for resolved commit activity line items when commit repository is unknown', async () => {
    const activeRepository = RepositoryFixture({
      name: 'getsentry/seer',
      provider: {id: 'integrations:github', name: 'GitHub'},
      url: 'https://github.com/getsentry/seer',
    });
    const resolvedCommitGroup = GroupFixture({
      id: '1351',
      activity: [
        {
          type: GroupActivityType.SET_RESOLVED_IN_COMMIT,
          id: 'resolved-commit-with-pr-repository',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            commit: CommitFixture({
              id: '42485aa330b1719b43faede3436717ee2ce8a1ed',
              pullRequest: PullRequestFixture({repository: activeRepository}),
              repository: RepositoryFixture({
                name: 'getsentry/seer',
                provider: {id: 'unknown', name: 'Unknown Provider'},
                status: RepositoryStatus.DISABLED,
                url: '',
              }),
            }),
          },
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider
        group={resolvedCommitGroup}
        project={resolvedCommitGroup.project}
      >
        <ActivitySection group={resolvedCommitGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText('Resolved')).toBeInTheDocument();
    expect(screen.getByTestId('activity-timeline')).toHaveTextContent(
      'Resolved by 42485aa on GitHub'
    );
    expect(screen.getByText(/on GitHub/)).toBeInTheDocument();
    expect(screen.queryByText(/Unknown Provider/)).not.toBeInTheDocument();
    expect(screen.getByRole('link', {name: /42485aa/})).toHaveAttribute(
      'href',
      'https://github.com/getsentry/seer/commit/42485aa330b1719b43faede3436717ee2ce8a1ed'
    );
  });

  it('renders fallback details for missing resolved commit activity line item data', async () => {
    const resolvedCommitGroup = GroupFixture({
      id: '1353',
      activity: [
        {
          type: GroupActivityType.SET_RESOLVED_IN_COMMIT,
          id: 'resolved-commit-missing-commit',
          dateCreated: '2020-01-01T00:00:00',
          data: {commit: null},
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider
        group={resolvedCommitGroup}
        project={resolvedCommitGroup.project}
      >
        <ActivitySection group={resolvedCommitGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText('Resolved')).toBeInTheDocument();
    expect(screen.getByText('in a commit')).toBeInTheDocument();
  });

  it('renders Seer activity', async () => {
    const seerGroup = GroupFixture({
      id: '1342',
      activity: [
        {
          type: GroupActivityType.SEER_RCA_COMPLETED,
          id: 'seer-rca-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {run_id: 123},
          user: null,
        },
        {
          type: GroupActivityType.TRIGGER_AUTOFIX,
          id: 'autofix-trigger-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {referrer: 'slack'},
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={seerGroup} project={seerGroup.project}>
        <ActivitySection group={seerGroup} />
      </GroupDataContextProvider>
    );
    expect(await screen.findByText('Root cause found')).toBeInTheDocument();
    expect(screen.getByText('Autofix triggered from Slack')).toBeInTheDocument();
  });

  it('renders a Seer early stop', async () => {
    const seerGroup = GroupFixture({
      id: '1342',
      activity: [
        {
          type: GroupActivityType.SEER_STOPPED,
          id: 'seer-stop-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            run_id: 123,
            reason: 'The API key expired.',
            suggestion: 'Rotate the key.',
          },
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={seerGroup} project={seerGroup.project}>
        <ActivitySection group={seerGroup} />
      </GroupDataContextProvider>
    );
    expect(await screen.findByText('Seer stopped early')).toBeInTheDocument();
    expect(screen.getByText('The API key expired.')).toBeInTheDocument();
    expect(screen.queryByText(/Rotate the key/)).not.toBeInTheDocument();
  });

  it('collapses Seer activity pairs across other activity', async () => {
    const seerGroup = GroupFixture({
      id: '1343',
      activity: [
        {
          type: GroupActivityType.SEER_CODING_COMPLETED,
          id: 'seer-coding-completed',
          dateCreated: '2020-01-01T00:30:00Z',
          data: {run_id: 123},
          user: null,
        },
        {
          type: GroupActivityType.SEER_CODING_STARTED,
          id: 'seer-coding-started',
          dateCreated: '2020-01-01T00:20:00Z',
          data: {run_id: 123},
          user: null,
        },
        {
          type: GroupActivityType.SEER_SOLUTION_COMPLETED,
          id: 'seer-solution-completed',
          dateCreated: '2020-01-01T00:15:00Z',
          data: {run_id: 123},
          user: null,
        },
        {
          type: GroupActivityType.SEER_SOLUTION_STARTED,
          id: 'seer-solution-started',
          dateCreated: '2020-01-01T00:09:00Z',
          data: {run_id: 123},
          user: null,
        },
        {
          type: GroupActivityType.SEER_RCA_COMPLETED,
          id: 'seer-rca-completed',
          dateCreated: '2020-01-01T00:05:00Z',
          data: {run_id: 123},
          user: null,
        },
        {
          type: GroupActivityType.NOTE,
          id: 'activity-during-rca',
          commentId: 'activity-during-rca',
          dateCreated: '2020-01-01T00:02:00Z',
          data: {text: 'Checked during analysis'},
          user,
        },
        {
          type: GroupActivityType.SEER_RCA_STARTED,
          id: 'seer-rca-started',
          dateCreated: '2020-01-01T00:00:00Z',
          data: {run_id: 123},
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={seerGroup} project={seerGroup.project}>
        <ActivitySection
          group={seerGroup}
          variant="standalone"
          items={buildActivityFeedItems({activities: seerGroup.activity}).map(item =>
            item.activity.id === 'seer-rca-completed'
              ? {...item, body: 'Completed analysis'}
              : item
          )}
        />
      </GroupDataContextProvider>
    );

    const timeline = await screen.findByTestId('activity-timeline');
    expect(timeline).toHaveTextContent('Root cause found in 5 minutes');
    expect(timeline).toHaveTextContent('Plan created in 6 minutes');
    expect(timeline).toHaveTextContent('Code changes suggested in 10 minutes');
    expect(timeline).toHaveTextContent('Checked during analysis');
    expect(screen.queryByText('Root cause analysis started')).not.toBeInTheDocument();
    expect(screen.queryByText('Plan started')).not.toBeInTheDocument();
    expect(screen.queryByText('Code changes started')).not.toBeInTheDocument();
    expect(screen.getByText('Completed analysis')).toBeVisible();
  });

  it('does not collapse a Seer pair across another Seer activity', async () => {
    const seerGroup = GroupFixture({
      id: '1343',
      activity: [
        {
          type: GroupActivityType.SEER_RCA_COMPLETED,
          id: 'seer-rca-completed',
          dateCreated: '2020-01-01T00:10:00Z',
          data: {run_id: 123},
          user: null,
        },
        {
          type: GroupActivityType.SEER_SOLUTION_STARTED,
          id: 'seer-solution-started',
          dateCreated: '2020-01-01T00:06:00Z',
          data: {run_id: 123},
          user: null,
        },
        {
          type: GroupActivityType.SEER_RCA_STARTED,
          id: 'seer-rca-started',
          dateCreated: '2020-01-01T00:00:00Z',
          data: {run_id: 123},
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={seerGroup} project={seerGroup.project}>
        <ActivitySection group={seerGroup} variant="standalone" />
      </GroupDataContextProvider>
    );

    expect(await screen.findByText('Root cause found')).toBeInTheDocument();
    expect(screen.getByText('Root cause analysis started')).toBeInTheDocument();
    expect(screen.getByText('Plan started')).toBeInTheDocument();
  });

  it.each([
    [
      GroupActivityType.SEER_RCA_STARTED,
      GroupActivityType.SEER_RCA_COMPLETED,
      'Root cause found',
    ],
    [
      GroupActivityType.SEER_SOLUTION_STARTED,
      GroupActivityType.SEER_SOLUTION_COMPLETED,
      'Plan created',
    ],
    [
      GroupActivityType.SEER_CODING_STARTED,
      GroupActivityType.SEER_CODING_COMPLETED,
      'Code changes suggested',
    ],
  ] as const)(
    'attributes a collapsed %s pair to the user who started it',
    async (startedType, completedType, title) => {
      const seerGroup = GroupFixture({
        id: '1343',
        activity: [
          {
            type: completedType,
            id: 'seer-completed',
            dateCreated: '2020-01-01T00:30:00Z',
            data: {run_id: 123},
            user: null,
          },
          {
            type: startedType,
            id: 'seer-started',
            dateCreated: '2020-01-01T00:20:00Z',
            data: {run_id: 123},
            user,
          },
        ],
        project,
      });

      render(
        <GroupDataContextProvider group={seerGroup} project={seerGroup.project}>
          <ActivitySection group={seerGroup} variant="standalone" />
        </GroupDataContextProvider>
      );

      expect(await screen.findByText(title)).toBeInTheDocument();
      expect(screen.getByTestId('user-activity-actor')).toBeInTheDocument();
      expect(screen.queryByRole('img', {name: 'Seer activity'})).not.toBeInTheDocument();
    }
  );

  it('collapses Seer PR iteration activity', async () => {
    const seerIterationGroup = GroupFixture({
      id: '1346',
      activity: [
        {
          type: GroupActivityType.SEER_ITERATION_COMPLETED,
          id: 'seer-iteration-2',
          dateCreated: '2020-01-01T00:00:01',
          data: {
            run_id: 456,
            iteration_index: 1,
            pull_requests: [
              {
                provider: 'github',
                pull_request: {
                  pr_number: 42,
                  pr_url: 'https://github.com/org/repo/pull/42',
                },
                repo_name: 'org/repo',
              },
            ],
          },
          user: null,
        },
        {
          type: GroupActivityType.SEER_ITERATION_STARTED,
          id: 'seer-iteration-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {run_id: 456, iteration_index: 1, referrer: 'github.check_suite'},
          user,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider
        group={seerIterationGroup}
        project={seerIterationGroup.project}
      >
        <ActivitySection group={seerIterationGroup} />
      </GroupDataContextProvider>
    );
    expect(await screen.findByTestId('activity-timeline')).toHaveTextContent(
      'Pull request #42 updated after CI failed'
    );
    expect(screen.getByTestId('user-activity-actor')).toBeInTheDocument();
    expect(screen.queryByText('1 second')).not.toBeInTheDocument();
    expect(screen.queryByText('Pull request iteration started')).not.toBeInTheDocument();
    expect(screen.getByRole('link', {name: '#42'})).toHaveAttribute(
      'href',
      'https://github.com/org/repo/pull/42'
    );
  });

  it('does not render missing pull request details in activity line items', async () => {
    const prGroup = GroupFixture({
      id: '1350',
      activity: [
        {
          type: GroupActivityType.SET_RESOLVED_IN_PULL_REQUEST,
          id: 'pr-missing-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {pullRequest: null},
          user: null,
        },
        {
          type: GroupActivityType.SET_RESOLVED_IN_PULL_REQUEST,
          id: 'pr-missing-2',
          dateCreated: '2020-01-01T00:01:00',
          data: {},
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={prGroup} project={prGroup.project}>
        <ActivitySection group={prGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findAllByText('Referenced in pull request')).toHaveLength(2);
    expect(screen.queryByText('in a pull request')).not.toBeInTheDocument();
  });

  it.each([
    [GroupActivityType.PULL_REQUEST_CLOSED, 'closed'],
    [GroupActivityType.PULL_REQUEST_REOPENED, 'reopened'],
    [GroupActivityType.PULL_REQUEST_MERGED, 'merged'],
    [GroupActivityType.PULL_REQUEST_UNLINKED, 'unlinked'],
  ] as const)('renders %s in the activity UI', async (type, action) => {
    const pullRequest = PullRequestFixture();
    const prGroup = GroupFixture({
      activity: [
        {
          type,
          id: `pr-${type}`,
          dateCreated: '2020-01-01T00:00:00',
          data: {pullRequest},
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={prGroup} project={prGroup.project}>
        <ActivitySection group={prGroup} />
      </GroupDataContextProvider>
    );

    expect(await screen.findByTestId('activity-timeline')).toHaveTextContent(
      `Pull request #3 ${action} on GitHub`
    );
    expect(screen.getByRole('link', {name: '#3'})).toHaveAttribute(
      'href',
      pullRequest.externalUrl
    );
  });

  it('renders Impact assessment details', async () => {
    const impactGroup = GroupFixture({
      activity: [
        {
          type: GroupActivityType.IMPACT_ASSESSMENT,
          id: 'impact-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            score: 73.5,
            level: 'high',
            description: 'Users cannot submit an order.',
            citations: [
              {
                source: 'event',
                reference: 'entire-event:event-id',
                claim: 'The request failed before order creation.',
              },
            ],
            sourceEventId: '7f4b9a95abc449a8a5afc3d1d2683a8b',
            runUuid: null,
            promptVersion: null,
          },
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={impactGroup} project={impactGroup.project}>
        <ActivitySection group={impactGroup} />
      </GroupDataContextProvider>,
      {organization: OrganizationFixture({features: ['seer-impact-assessment']})}
    );

    const timeline = await screen.findByTestId('activity-timeline');
    expect(timeline).toHaveTextContent('Impact assessed as High (73.5)');
    expect(timeline).toHaveTextContent('Users cannot submit an order.');
    expect(timeline).not.toHaveTextContent('Citations:');
  });

  it('hides Impact assessments without the impact assessment feature', async () => {
    const impactGroup = GroupFixture({
      activity: [
        {
          type: GroupActivityType.IMPACT_ASSESSMENT,
          id: 'impact-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            score: 73.5,
            level: 'high',
            description: 'Users cannot submit an order.',
            citations: [],
            sourceEventId: '7f4b9a95abc449a8a5afc3d1d2683a8b',
            runUuid: null,
            promptVersion: null,
          },
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={impactGroup} project={impactGroup.project}>
        <ActivitySection group={impactGroup} />
      </GroupDataContextProvider>,
      {organization: OrganizationFixture()}
    );

    const timeline = await screen.findByTestId('activity-timeline');
    expect(timeline).not.toHaveTextContent('Impact assessed');
    expect(timeline).not.toHaveTextContent('Users cannot submit an order.');
  });

  it('renders Impact assessment citations with the citations flag', async () => {
    const impactGroup = GroupFixture({
      activity: [
        {
          type: GroupActivityType.IMPACT_ASSESSMENT,
          id: 'impact-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            score: 73.5,
            level: 'high',
            description: 'Users cannot submit an order.',
            citations: [
              {
                source: 'event',
                reference: 'entire-event:event-id',
                claim: 'The request failed before order creation.',
              },
            ],
            sourceEventId: '7f4b9a95abc449a8a5afc3d1d2683a8b',
            runUuid: null,
            promptVersion: null,
          },
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={impactGroup} project={impactGroup.project}>
        <ActivitySection group={impactGroup} />
      </GroupDataContextProvider>,
      {
        organization: OrganizationFixture({
          features: ['seer-impact-assessment', 'seer-impact-assessment-citations'],
        }),
      }
    );

    const timeline = await screen.findByTestId('activity-timeline');
    expect(timeline).toHaveTextContent('Citations:');
    expect(screen.getByTestId('impact-activity-details')).toBeInTheDocument();

    const alphaBadge = screen.getByLabelText('alpha');
    expect(alphaBadge).toBeInTheDocument();
    await userEvent.hover(alphaBadge);
    expect(
      await screen.findByText('This feature is internal and available for QA purposes')
    ).toBeInTheDocument();

    await userEvent.hover(screen.getByText('event'));
    expect(await screen.findByText('Source Event')).toBeInTheDocument();
    expect(screen.getByRole('link', {name: '7f4b9a95'})).toHaveAttribute(
      'href',
      `/organizations/org-slug/issues/${impactGroup.id}/events/7f4b9a95abc449a8a5afc3d1d2683a8b/`
    );
    expect(
      await screen.findByText('The request failed before order creation.')
    ).toBeInTheDocument();
  });

  it('renders a link from an investigation', async () => {
    const linkedGroup = GroupFixture({
      activity: [
        {
          type: GroupActivityType.INVESTIGATION_LINKED,
          id: 'investigation-link-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            investigation: {id: '42', title: 'Checkout latency', status: 'active'},
            hypothesisId: 'h-1',
            hypothesisStatement: 'Payment retries exhaust the pool',
            reason: 'Its timeouts start with the deploy.',
          },
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={linkedGroup} project={linkedGroup.project}>
        <ActivitySection group={linkedGroup} variant="standalone" />
      </GroupDataContextProvider>,
      {organization: OrganizationFixture()}
    );

    const timeline = await screen.findByTestId('activity-timeline');
    expect(timeline).toHaveTextContent('Mentioned in Checkout latency');
    expect(timeline).toHaveTextContent('Its timeouts start with the deploy.');
    expect(timeline).toHaveTextContent('Payment retries exhaust the pool');
    expect(screen.getByText('Evidence:')).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'Checkout latency'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/seer/investigations/42/'
    );
    expect(screen.getByLabelText('Seer activity')).toBeInTheDocument();
  });

  it('leaves the hypothesis out of an investigation link in the sidebar', async () => {
    const linkedGroup = GroupFixture({
      activity: [
        {
          type: GroupActivityType.INVESTIGATION_LINKED,
          id: 'investigation-link-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            investigation: {id: '42', title: 'Checkout latency', status: 'active'},
            hypothesisId: 'h-1',
            hypothesisStatement: 'Payment retries exhaust the pool',
            reason: 'Its timeouts start with the deploy.',
          },
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={linkedGroup} project={linkedGroup.project}>
        <ActivitySection group={linkedGroup} />
      </GroupDataContextProvider>,
      {organization: OrganizationFixture()}
    );

    const timeline = await screen.findByTestId('activity-timeline');
    expect(timeline).toHaveTextContent('Mentioned in Checkout latency');
    expect(timeline).not.toHaveTextContent('Payment retries exhaust the pool');
    expect(timeline).not.toHaveTextContent('Its timeouts start with the deploy.');
  });

  it('renders a link from a deleted investigation without details', async () => {
    const linkedGroup = GroupFixture({
      activity: [
        {
          type: GroupActivityType.INVESTIGATION_LINKED,
          id: 'investigation-link-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            investigation: null,
            hypothesisId: 'h-1',
            hypothesisStatement: 'Payment retries exhaust the pool',
            reason: 'Its timeouts start with the deploy.',
          },
          user: null,
        },
      ],
      project,
    });

    render(
      <GroupDataContextProvider group={linkedGroup} project={linkedGroup.project}>
        <ActivitySection group={linkedGroup} />
      </GroupDataContextProvider>,
      {organization: OrganizationFixture()}
    );

    const timeline = await screen.findByTestId('activity-timeline');
    expect(timeline).toHaveTextContent('Mentioned in a deleted investigation');
    expect(timeline).not.toHaveTextContent('Payment retries exhaust the pool');
    expect(screen.queryByRole('link', {name: /investigation/})).not.toBeInTheDocument();
  });

  describe('linked pull requests', () => {
    const pullRequest = PullRequestFixture({title: 'Handle missing users'});
    const referencedGroup = GroupFixture({
      id: '1503',
      activity: [
        ActivityFeedFixture({
          id: 'pr-reference',
          type: GroupActivityType.SET_RESOLVED_IN_PULL_REQUEST,
          data: {pullRequest},
        }),
      ],
      project,
    });

    function mockLinkedPullRequests() {
      return MockApiClient.addMockResponse({
        url: `/organizations/org-slug/issues/${referencedGroup.id}/pull-requests/`,
        match: [MockApiClient.matchQuery({expand: 'checksAndReview'})],
        body: {
          pullRequests: [
            {
              ...pullRequest,
              checksStatus: null,
              dateLinked: '2024-01-01T00:00:00Z',
              reviewStatus: null,
              status: 'open',
            },
          ],
        },
      });
    }

    it('shows the linked pull request below a pull request reference', async () => {
      mockLinkedPullRequests();

      render(
        <GroupDataContextProvider
          group={referencedGroup}
          project={referencedGroup.project}
        >
          <ActivitySection group={referencedGroup} variant="standalone" />
        </GroupDataContextProvider>
      );

      expect(await screen.findByTestId('loading-placeholder')).toBeInTheDocument();
      const linkedPullRequests = await screen.findByRole('list', {
        name: 'Linked pull requests',
      });
      expect(
        within(linkedPullRequests).getByText('Handle missing users')
      ).toBeInTheDocument();
      expect(screen.queryByTestId('loading-placeholder')).not.toBeInTheDocument();
    });

    it('does not show linked pull requests in the sidebar', async () => {
      const request = mockLinkedPullRequests();

      render(
        <GroupDataContextProvider
          group={referencedGroup}
          project={referencedGroup.project}
        >
          <ActivitySection group={referencedGroup} />
        </GroupDataContextProvider>
      );

      expect(await screen.findByTestId('activity-timeline')).toBeInTheDocument();
      expect(
        screen.queryByRole('list', {name: 'Linked pull requests'})
      ).not.toBeInTheDocument();
      expect(request).not.toHaveBeenCalled();
    });
  });

  describe('started investigations', () => {
    const startedGroup = GroupFixture({
      activity: [
        {
          type: GroupActivityType.INVESTIGATION_STARTED,
          id: 'investigation-started-1',
          dateCreated: '2020-01-01T00:00:00',
          data: {
            investigation: {
              id: '42',
              title: 'Checkout latency',
              status: 'active',
              summary: 'Checkout retries increased',
              summaryDescription: 'The connection pool was exhausted.',
              suggestedActions: [
                {
                  id: '1',
                  title: 'Widen the monitor interval',
                  primary: true,
                  kind: 'update_monitor',
                  rationale: 'Retries usually recover within ten minutes.',
                  impact: 'Fewer alerts during recovery.',
                },
              ],
            },
          },
          source: 'system',
          user: null,
        },
      ],
      project,
    });

    it('shows findings and read-only suggestions in the full timeline', async () => {
      render(
        <GroupDataContextProvider group={startedGroup} project={project}>
          <ActivitySection group={startedGroup} variant="standalone" />
        </GroupDataContextProvider>
      );

      const preview = within(
        await screen.findByRole('region', {name: 'Investigation details'})
      );
      expect(
        preview.getByText(
          'Checkout retries increased. The connection pool was exhausted.'
        )
      ).toBeVisible();
      await userEvent.click(preview.getByRole('button', {name: 'Show more'}));
      expect(preview.getByText('Widen the monitor interval.')).toBeVisible();
      expect(
        preview.getByText('Retries usually recover within ten minutes.')
      ).toBeVisible();
      expect(preview.getByText('Fewer alerts during recovery.')).toBeVisible();
      expect(preview.getAllByRole('button')).toEqual([
        preview.getByRole('button', {name: 'Show less'}),
      ]);
      expect(screen.getByRole('link', {name: 'Checkout latency'})).toHaveAttribute(
        'href',
        '/organizations/org-slug/seer/investigations/42/'
      );
    });

    it('renders the Seer activity in the sidebar without the preview', async () => {
      const captureMessage = jest.spyOn(Sentry, 'captureMessage');
      render(
        <GroupDataContextProvider group={startedGroup} project={startedGroup.project}>
          <ActivitySection group={startedGroup} />
        </GroupDataContextProvider>,
        {organization: OrganizationFixture()}
      );

      const timeline = await screen.findByTestId('activity-timeline');
      expect(timeline).toHaveTextContent('Started investigation Checkout latency');
      expect(screen.getByRole('link', {name: 'Checkout latency'})).toHaveAttribute(
        'href',
        '/organizations/org-slug/seer/investigations/42/'
      );
      expect(screen.getByLabelText('Seer activity')).toBeInTheDocument();
      expect(screen.queryByTestId('user-activity-actor')).not.toBeInTheDocument();
      expect(captureMessage).not.toHaveBeenCalled();
      expect(
        screen.queryByRole('region', {name: 'Investigation details'})
      ).not.toBeInTheDocument();
    });
  });
});
