import styled from '@emotion/styled';
import {CommitFixture} from 'sentry-fixture/commit';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {CustomCommitsResolutionModal} from './customCommitsResolutionModal';

describe('CustomCommitsResolutionModal', () => {
  let commitsMock: any;
  beforeEach(() => {
    commitsMock = MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/commits/',
      body: [CommitFixture()],
    });
  });

  it('can select a commit', async () => {
    const onSelected = jest.fn();

    const wrapper = styled((p: any) => p.children);
    render(
      <CustomCommitsResolutionModal
        Header={p => <span>{p.children}</span>}
        Body={wrapper()}
        Footer={wrapper()}
        orgSlug="org-slug"
        projectSlug="project-slug"
        onSelected={onSelected}
        closeModal={jest.fn()}
      />
    );

    await waitFor(() => {
      expect(commitsMock).toHaveBeenCalled();
    });

    await selectEvent.openMenu(screen.getByText('e.g. d86b832'));
    expect(
      await screen.findByText(/f7f395d · example\/repo-name · Foo Bar/)
    ).toBeInTheDocument();

    await userEvent.click(
      screen.getByText('(improve) Add Links to Spike-Protection Email (#2408)')
    );
    await userEvent.click(screen.getByRole('button', {name: 'Resolve'}));

    expect(onSelected).toHaveBeenCalledWith(
      expect.objectContaining({
        inCommit: {
          commit: 'f7f395d14b2fe29a4e253bf1d3094d61e6ad4434',
          repository: 'example/repo-name',
        },
      })
    );
  });

  it('can select a commit whose author has no name', async () => {
    const onSelected = jest.fn();
    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/commits/',
      body: [CommitFixture({author: {email: 'unmapped@example.com', name: null} as any})],
    });

    const wrapper = styled((p: any) => p.children);
    render(
      <CustomCommitsResolutionModal
        Header={p => <span>{p.children}</span>}
        Body={wrapper()}
        Footer={wrapper()}
        orgSlug="org-slug"
        projectSlug="project-slug"
        onSelected={onSelected}
        closeModal={jest.fn()}
      />
    );

    await selectEvent.select(
      screen.getByText('e.g. d86b832'),
      '(improve) Add Links to Spike-Protection Email (#2408)'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Resolve'}));

    await waitFor(() => {
      expect(onSelected).toHaveBeenCalledWith(
        expect.objectContaining({
          inCommit: {
            commit: 'f7f395d14b2fe29a4e253bf1d3094d61e6ad4434',
            repository: 'example/repo-name',
          },
        })
      );
    });
  });

  it('can filter commits via typeahead and select a filtered result', async () => {
    const onSelected = jest.fn();
    const filteredCommit = CommitFixture({
      id: 'abc123filtered',
      message: 'Filtered commit message',
    });

    // Mock for filtered search
    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/commits/',
      body: [filteredCommit],
      match: [MockApiClient.matchQuery({query: 'abc'})],
    });

    const wrapper = styled((p: any) => p.children);
    render(
      <CustomCommitsResolutionModal
        Header={p => <span>{p.children}</span>}
        Body={wrapper()}
        Footer={wrapper()}
        orgSlug="org-slug"
        projectSlug="project-slug"
        onSelected={onSelected}
        closeModal={jest.fn()}
      />
    );

    // Wait for initial load
    await waitFor(() => {
      expect(commitsMock).toHaveBeenCalled();
    });

    // Type in the search box to filter
    const selectInput = screen.getByRole('combobox');
    await userEvent.type(selectInput, 'abc');

    // Wait for filtered results to appear and select the commit
    await selectEvent.select(screen.getByRole('combobox'), 'Filtered commit message');

    await userEvent.click(screen.getByRole('button', {name: 'Resolve'}));

    expect(onSelected).toHaveBeenCalledWith(
      expect.objectContaining({
        inCommit: {commit: 'abc123filtered', repository: 'example/repo-name'},
      })
    );
  });

  it('lists a commit picked from search results once', async () => {
    // Both responses have the commit, but as different objects.
    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/commits/',
      body: [CommitFixture(), CommitFixture({id: 'other', message: 'Other commit'})],
    });
    const searchMock = MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/commits/',
      body: [CommitFixture()],
      match: [MockApiClient.matchQuery({query: 'f7f'})],
    });

    const wrapper = styled((p: any) => p.children);
    render(
      <CustomCommitsResolutionModal
        Header={p => <span>{p.children}</span>}
        Body={wrapper()}
        Footer={wrapper()}
        orgSlug="org-slug"
        projectSlug="project-slug"
        onSelected={jest.fn()}
        closeModal={jest.fn()}
      />
    );

    await userEvent.type(screen.getByRole('combobox'), 'f7f');
    await waitFor(() => {
      expect(searchMock).toHaveBeenCalled();
    });
    await userEvent.click(await screen.findByRole('option', {name: /Spike-Protection/}));

    await selectEvent.openMenu(screen.getByRole('combobox'));
    expect(await screen.findByRole('option', {name: /Other commit/})).toBeInTheDocument();
    expect(screen.getAllByRole('option')).toHaveLength(2);
  });
});
