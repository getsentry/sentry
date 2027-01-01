import {render, screen} from 'sentry-test/reactTestingLibrary';

import {GitHubInstallationCallout} from './gitHubInstallationCallout';

describe('GitHubInstallationCallout', () => {
  it('explains that the GitHub sign-in step confirms the installation', () => {
    render(<GitHubInstallationCallout />);

    expect(
      screen.getByText(/sign in to GitHub so Sentry can confirm your GitHub account/)
    ).toBeInTheDocument();
  });
});
