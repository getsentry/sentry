import {ImageFixture} from 'sentry-fixture/image';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {ImageStatus} from 'sentry/types/debugImage';

import {Candidates} from './candidates';

describe('Candidates', () => {
  const organization = OrganizationFixture();
  const candidates = ImageFixture().candidates!;

  it('hides not found candidates when the image was found', () => {
    render(
      <Candidates
        candidates={candidates}
        organization={organization}
        projSlug="project-slug"
        imageStatus={ImageStatus.FOUND}
        hasReprocessWarning={false}
        isLoading={false}
        onDelete={jest.fn()}
      />
    );

    expect(screen.getByText('Belgium')).toBeInTheDocument();
    expect(screen.getByText('Austria')).toBeInTheDocument();
    expect(screen.queryByText('Microsoft')).not.toBeInTheDocument();
  });

  it('shows only matching candidates when searching', async () => {
    render(
      <Candidates
        candidates={candidates}
        organization={organization}
        projSlug="project-slug"
        imageStatus={ImageStatus.FOUND}
        hasReprocessWarning={false}
        isLoading={false}
        onDelete={jest.fn()}
      />
    );

    await userEvent.type(
      screen.getByPlaceholderText('Search debug file candidates'),
      'belgium'
    );

    expect(screen.getByText('Belgium')).toBeInTheDocument();
    expect(screen.queryByText('Austria')).not.toBeInTheDocument();
  });

  it('shows every candidate when the filter and the search are reset', async () => {
    render(
      <Candidates
        candidates={candidates}
        organization={organization}
        projSlug="project-slug"
        imageStatus={ImageStatus.FOUND}
        hasReprocessWarning={false}
        isLoading={false}
        onDelete={jest.fn()}
      />
    );

    await userEvent.type(
      screen.getByPlaceholderText('Search debug file candidates'),
      'nothing matches this'
    );
    await userEvent.click(await screen.findByRole('button', {name: 'Reset filter'}));
    await userEvent.click(screen.getByRole('button', {name: 'Clear search bar'}));

    expect(screen.getByText('Microsoft')).toBeInTheDocument();
    expect(screen.getByText('Belgium')).toBeInTheDocument();
  });

  it('keeps applying the search when the candidates change', async () => {
    const {rerender} = render(
      <Candidates
        candidates={candidates}
        organization={organization}
        projSlug="project-slug"
        imageStatus={ImageStatus.FOUND}
        hasReprocessWarning={false}
        isLoading={false}
        onDelete={jest.fn()}
      />
    );

    await userEvent.type(
      screen.getByPlaceholderText('Search debug file candidates'),
      'belgium'
    );
    rerender(
      <Candidates
        candidates={candidates.filter(candidate => candidate.source_name !== 'Austria')}
        organization={organization}
        projSlug="project-slug"
        imageStatus={ImageStatus.FOUND}
        hasReprocessWarning={false}
        isLoading={false}
        onDelete={jest.fn()}
      />
    );

    expect(screen.getByText('Belgium')).toBeInTheDocument();
    expect(screen.queryByText('America')).not.toBeInTheDocument();
  });
});
