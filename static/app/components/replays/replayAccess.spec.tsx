import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ReplayAccess, ReplayAccessFallbackAlert} from './replayAccess';

describe('ReplayAccess', () => {
  const organizationWithoutReplayAccess = OrganizationFixture({
    access: OrganizationFixture().access.filter(scope => scope !== 'replay:read'),
  });

  it('renders children when the user has the replay:read scope', () => {
    const organization = OrganizationFixture();

    render(
      <ReplayAccess fallback={<div>No access</div>}>
        <div>Has access</div>
      </ReplayAccess>,
      {organization}
    );

    expect(screen.getByText('Has access')).toBeInTheDocument();
    expect(screen.queryByText('No access')).not.toBeInTheDocument();
  });

  it('renders fallback when the user lacks the replay:read scope', () => {
    render(
      <ReplayAccess fallback={<div>No access</div>}>
        <div>Has access</div>
      </ReplayAccess>,
      {organization: organizationWithoutReplayAccess}
    );

    expect(screen.queryByText('Has access')).not.toBeInTheDocument();
    expect(screen.getByText('No access')).toBeInTheDocument();
  });

  it('renders null fallback by default when user does not have access', () => {
    const {container} = render(
      <ReplayAccess>
        <div>Has access</div>
      </ReplayAccess>,
      {organization: organizationWithoutReplayAccess}
    );

    expect(screen.queryByText('Has access')).not.toBeInTheDocument();
    expect(container).toBeEmptyDOMElement();
  });
});

describe('ReplayAccessFallbackAlert', () => {
  it('renders the access denied alert message', () => {
    render(<ReplayAccessFallbackAlert />);

    expect(screen.getByText("You don't have access to this feature")).toBeInTheDocument();
  });
});
