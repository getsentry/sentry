import {ImageFixture} from 'sentry-fixture/image';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {ImageStatus} from 'sentry/types/debugImage';

import {Candidates} from './candidates';

describe('Candidates', () => {
  const organization = OrganizationFixture();
  const {candidates} = ImageFixture();

  function renderCandidates() {
    return render(
      <Candidates
        candidates={candidates!}
        organization={organization}
        projSlug="project-slug"
        imageStatus={ImageStatus.FOUND}
        hasReprocessWarning={false}
        isLoading={false}
        onDelete={jest.fn()}
      />
    );
  }

  it('hides not found candidates by default', () => {
    renderCandidates();

    expect(screen.getByText('Belgium')).toBeInTheDocument();
    expect(screen.getByText('Austria')).toBeInTheDocument();
    expect(screen.queryByText('Microsoft')).not.toBeInTheDocument();
  });

  it('filters candidates by search term', async () => {
    renderCandidates();

    await userEvent.type(
      screen.getByPlaceholderText('Search debug file candidates'),
      'belgium'
    );

    await waitFor(() => expect(screen.queryByText('Austria')).not.toBeInTheDocument());
    expect(screen.getByText('Belgium')).toBeInTheDocument();
  });

  it('resets the filter and the search when nothing matches', async () => {
    renderCandidates();

    await userEvent.type(
      screen.getByPlaceholderText('Search debug file candidates'),
      'nothing matches this'
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Reset filter'}));
    await userEvent.click(screen.getByRole('button', {name: 'Clear search bar'}));

    expect(screen.getByText('Microsoft')).toBeInTheDocument();
    expect(screen.getByText('Belgium')).toBeInTheDocument();
  });
});
