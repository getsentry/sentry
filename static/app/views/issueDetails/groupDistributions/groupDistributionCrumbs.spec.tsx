import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {GroupIdProvider} from 'sentry/views/issueDetails/groupIdContext';

import {GroupDistributionCrumbs} from './groupDistributionCrumbs';
import {DrawerTab} from './types';

const group = GroupFixture();
const project = ProjectFixture();

const initialRouterConfig = {
  location: {
    pathname: `/organizations/org-slug/issues/${group.id}/`,
    query: {drawer: 'distributions', tagKey: 'user'},
  },
  route: '/organizations/:orgId/issues/:groupId/',
};

function ExampleGroupDistributionCrumbs({tab = DrawerTab.TAGS}: {tab?: DrawerTab}) {
  return (
    <GroupIdProvider groupId={group.id}>
      <GroupDistributionCrumbs group={group} project={project} tab={tab} />
    </GroupIdProvider>
  );
}

describe('GroupDistributionCrumbs', () => {
  it('shows Export All option when organization has discover-query feature', async () => {
    render(<ExampleGroupDistributionCrumbs />, {
      organization: OrganizationFixture({features: ['discover-query']}),
      initialRouterConfig,
    });

    expect(screen.getByText('user')).toHaveAttribute('aria-current', 'location');
    await userEvent.click(screen.getByRole('button', {name: 'Export options'}));

    expect(
      screen.getByRole('menuitemradio', {name: 'Export Page to CSV'})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('menuitemradio', {name: 'Export All to CSV'})
    ).toBeInTheDocument();
  });

  it('uses org-prefixed URL for page export', async () => {
    const organization = OrganizationFixture({features: ['discover-query']});
    const openSpy = jest.spyOn(window, 'open').mockImplementation(() => null);

    render(<ExampleGroupDistributionCrumbs />, {organization, initialRouterConfig});

    await userEvent.click(screen.getByRole('button', {name: 'Export options'}));
    await userEvent.click(
      screen.getByRole('menuitemradio', {name: 'Export Page to CSV'})
    );

    expect(openSpy).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/projects/${project.slug}/issues/${group.id}/tags/user/export/`,
      '_blank'
    );

    openSpy.mockRestore();
  });

  it('disables Export All option when organization does not have discover-query feature', async () => {
    render(<ExampleGroupDistributionCrumbs />, {
      organization: OrganizationFixture({features: []}),
      initialRouterConfig,
    });

    await userEvent.click(screen.getByRole('button', {name: 'Export options'}));

    expect(
      screen.getByRole('menuitemradio', {name: 'Export Page to CSV'})
    ).toBeInTheDocument();
    const exportAllItem = screen.getByRole('menuitemradio', {name: 'Export All to CSV'});
    expect(exportAllItem).toHaveAttribute('aria-disabled', 'true');

    await userEvent.hover(exportAllItem);
    expect(
      await screen.findByText('This feature is not available for your organization')
    ).toBeInTheDocument();
  });

  it('renders the export after the current tag key', () => {
    render(<ExampleGroupDistributionCrumbs />, {
      organization: OrganizationFixture({features: ['discover-query']}),
      initialRouterConfig,
    });

    const navigation = screen.getByRole('navigation', {name: 'Breadcrumbs'});
    expect(navigation).toContainElement(screen.getByText('user'));
    expect(navigation).toContainElement(
      screen.getByRole('button', {name: 'Export options'})
    );
  });

  it('does not offer export for feature flags', () => {
    render(<ExampleGroupDistributionCrumbs tab={DrawerTab.FEATURE_FLAGS} />, {
      organization: OrganizationFixture({features: ['discover-query']}),
      initialRouterConfig,
    });

    expect(screen.getByText('user')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Export options'})
    ).not.toBeInTheDocument();
  });
});
