import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import AutomationsLayout from 'sentry/views/seerWorkflows';

describe('AutomationsLayout', () => {
  const organization = OrganizationFixture({features: ['seer-automations']});

  it('renders the Automations title with an alpha badge', () => {
    render(<AutomationsLayout />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/organizations/org-slug/seer/automations/'},
      },
    });

    expect(screen.getByRole('heading', {name: 'Automations'})).toBeInTheDocument();
    expect(screen.getByLabelText('alpha')).toBeInTheDocument();
  });

  it('links the Automations and Runs tabs', () => {
    render(<AutomationsLayout />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/organizations/org-slug/seer/automations/'},
      },
    });

    expect(screen.getByRole('tab', {name: 'Automations'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/seer/automations/'
    );
    expect(screen.getByRole('tab', {name: 'Runs'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/seer/automations/runs/'
    );
  });

  it.each([
    ['/organizations/org-slug/seer/automations/', 'Automations'],
    ['/organizations/org-slug/seer/automations/runs/', 'Runs'],
  ])('selects the matching tab on %s', (pathname, tabName) => {
    render(<AutomationsLayout />, {
      organization,
      initialRouterConfig: {location: {pathname}},
    });

    expect(screen.getByRole('tab', {name: tabName})).toHaveAttribute(
      'aria-selected',
      'true'
    );
  });
});
