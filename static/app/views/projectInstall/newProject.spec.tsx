import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import NewProject from './newProject';

jest.mock('sentry/views/projectInstall/scmCreateProject', () => ({
  ScmCreateProject: () => <div>SCM project creation</div>,
}));

describe('NewProject', () => {
  it('renders the SCM flow', () => {
    render(<NewProject />, {organization: OrganizationFixture({features: []})});

    expect(screen.getByText('SCM project creation')).toBeInTheDocument();
  });
});
