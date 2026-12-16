import {ActivityFeedFixture} from 'sentry-fixture/activityFeed';
import {GroupFixture} from 'sentry-fixture/group';
import {ProjectFixture} from 'sentry-fixture/project';
import {UserFixture} from 'sentry-fixture/user';

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  waitForElementToBeRemoved,
} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {TeamStore} from 'sentry/stores/teamStore';
import {GroupActivityType} from 'sentry/types/group';
import {GroupIdProvider} from 'sentry/views/issueDetails/groupIdContext';

import {ActivityDrawer} from './activityDrawer';

describe('ActivityDrawer', () => {
  const project = ProjectFixture();
  const group = GroupFixture({id: '1337', project});

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    TeamStore.reset();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/1337/',
      body: group,
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});
  });

  function renderDrawer() {
    return render(
      <GroupIdProvider groupId={group.id}>
        <ActivityDrawer />
      </GroupIdProvider>,
      {
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/issues/1337/',
            query: {drawer: 'activity'},
          },
        },
      }
    );
  }

  it('replaces the comments filter in the URL and removes it for all activity', async () => {
    const {router} = renderDrawer();
    router.navigate('/organizations/org-slug/issues/1337/?drawer=activity&project=1');

    await userEvent.click(await screen.findByRole('radio', {name: 'Comments'}));
    await waitFor(() =>
      expect(router.location.query).toEqual({
        drawer: 'activity',
        project: '1',
        filter: 'comments',
      })
    );
    await userEvent.click(screen.getByRole('radio', {name: 'All activity'}));
    await waitFor(() =>
      expect(router.location.query).toEqual({drawer: 'activity', project: '1'})
    );
    router.navigate(-1);

    await waitFor(() => expect(router.location.query).toEqual({drawer: 'activity'}));
  });

  it('creates, edits, and deletes a comment by reference in the cached activity', async () => {
    const commentId = '123';
    const comment = 'A comment from the drawer';
    const editedComment = 'Updated comment';
    const note = ActivityFeedFixture({
      id: '987',
      commentId,
      data: {text: comment},
      user: UserFixture(),
    });
    const editedNote = {...note, data: {text: editedComment}};
    const issueUrl = '/organizations/org-slug/issues/1337/';
    const commentUrl = `${issueUrl}comments/${commentId}/`;
    const issue = GroupFixture({
      ...group,
      numComments: 0,
      activity: [
        ActivityFeedFixture({
          id: commentId,
          type: GroupActivityType.SET_RESOLVED,
          data: {},
        }),
      ],
    });
    MockApiClient.addMockResponse({url: issueUrl, body: issue});
    const postMock = MockApiClient.addMockResponse({
      url: `${issueUrl}comments/`,
      method: 'POST',
      match: [MockApiClient.matchData({text: comment})],
      body: note,
    });
    const editMock = MockApiClient.addMockResponse({
      url: commentUrl,
      method: 'PUT',
      match: [MockApiClient.matchData({text: editedComment})],
      // An Activity-backed response can have a different row id from the cached GALE.
      body: {...editedNote, id: commentId},
    });
    const deleteMock = MockApiClient.addMockResponse({url: commentUrl, method: 'DELETE'});
    render(
      <GroupIdProvider groupId={group.id}>
        <ActivityDrawer />
      </GroupIdProvider>,
      {initialRouterConfig: {location: {pathname: issueUrl, query: {drawer: 'activity'}}}}
    );

    const editor = await screen.findByRole('combobox', {name: 'Add a comment'});
    const refresh = Promise.withResolvers<void>();
    const issueWithComment = {...issue, numComments: 1};
    const refreshAfterPost = MockApiClient.addMockResponse({
      url: issueUrl,
      body: {...issueWithComment, activity: [note, ...issue.activity]},
      asyncDelay: refresh.promise,
    });
    // user-event does not yet recognize contenteditable="plaintext-only".
    editor.setAttribute('contenteditable', 'true');
    await userEvent.type(editor, comment);
    await userEvent.click(screen.getByRole('button', {name: 'Comment'}));

    await waitFor(() => expect(postMock).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(comment)).toBeInTheDocument();
    expect(screen.getByLabelText('1 comment')).toBeInTheDocument();
    await waitFor(() => expect(refreshAfterPost).toHaveBeenCalledTimes(1));

    const refreshAfterEdit = MockApiClient.addMockResponse({
      url: issueUrl,
      body: {...issueWithComment, activity: [editedNote, ...issue.activity]},
      asyncDelay: refresh.promise,
    });

    await userEvent.click(screen.getByRole('button', {name: 'Comment Actions'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Edit'}));
    const editInput = screen.getByRole('combobox', {name: 'Edit comment'});
    editInput.setAttribute('contenteditable', 'true');
    await userEvent.clear(editInput);
    await userEvent.type(editInput, editedComment);
    await userEvent.click(screen.getByRole('button', {name: 'Save comment'}));

    expect(await screen.findByText(editedComment)).toBeInTheDocument();
    expect(editMock).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(refreshAfterEdit).toHaveBeenCalledTimes(1));
    await act(() => {
      refresh.resolve();
      return refresh.promise;
    });
    expect(screen.getByText(editedComment)).toBeInTheDocument();
    expect(screen.getByText('Resolved')).toBeInTheDocument();
    expect(screen.getByLabelText('1 comment')).toBeInTheDocument();

    MockApiClient.addMockResponse({url: issueUrl, body: issue});
    renderGlobalModal();
    await userEvent.click(screen.getByRole('button', {name: 'Comment Actions'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Remove'}));
    const commentRemoved = waitForElementToBeRemoved(() =>
      screen.queryByText(editedComment)
    );
    await userEvent.click(screen.getByRole('button', {name: 'Remove comment'}));

    await commentRemoved;
    expect(deleteMock).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Resolved')).toBeInTheDocument();
    expect(screen.queryByLabelText('1 comment')).not.toBeInTheDocument();
  });
});
