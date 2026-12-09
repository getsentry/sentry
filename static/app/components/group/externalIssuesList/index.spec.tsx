import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ExternalIssueListContent} from '.';

describe('ExternalIssueListContent', () => {
  const organization = OrganizationFixture();

  it('renders setup CTA', () => {
    render(
      <ExternalIssueListContent integrations={[]} isLoading={false} linkedIssues={[]} />,
      {organization}
    );
    expect(
      screen.getByRole('link', {name: 'Track this issue in Jira, GitHub, etc.'})
    ).toBeInTheDocument();
  });

  it('renders linked issues', () => {
    render(
      <ExternalIssueListContent
        integrations={[]}
        isLoading={false}
        linkedIssues={[
          {
            key: 'github-321',
            displayName: 'Test-Sentry/github-test#13',
            title: 'SyntaxError: XYZ',
            url: 'https://github.com/Test-Sentry/github-test/issues/13',
            onUnlink: jest.fn(),
          },
        ]}
      />,
      {organization}
    );
    expect(
      screen.getByRole('link', {name: 'Test-Sentry/github-test#13'})
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('link', {name: 'Track this issue in Jira, GitHub, etc.'})
    ).not.toBeInTheDocument();
  });
});
