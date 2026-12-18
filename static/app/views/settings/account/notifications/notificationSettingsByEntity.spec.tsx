import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {ConfigStore} from 'sentry/stores/configStore';

import {NotificationSettingsByEntity} from './notificationSettingsByEntity';

describe('NotificationSettingsByEntity', () => {
  afterEach(() => {
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
  });

  it('should default to the subdomain org', async () => {
    const organization = OrganizationFixture();
    const otherOrganization = OrganizationFixture({
      id: '2',
      slug: 'other-org',
      name: 'other org',
    });
    ConfigStore.set('customerDomain', {
      ...ConfigStore.get('customerDomain')!,
      subdomain: otherOrganization.slug,
    });
    const projectsMock = MockApiClient.addMockResponse({
      url: `/organizations/${otherOrganization.slug}/projects/`,
      method: 'GET',
      body: [],
    });

    render(
      <NotificationSettingsByEntity
        organizations={[organization, otherOrganization]}
        notificationType="alerts"
        notificationOptions={[]}
        handleRemoveNotificationOption={jest.fn()}
        handleAddNotificationOption={jest.fn()}
        handleEditNotificationOption={jest.fn()}
        entityType={'project' as const}
      />
    );
    expect(await screen.findByText(otherOrganization.name)).toBeInTheDocument();
    expect(projectsMock).toHaveBeenCalledTimes(1);
  });

  it('preserves the referrer and hash when switching organizations', async () => {
    const organization = OrganizationFixture();
    const other = OrganizationFixture({id: '4', slug: 'other-org', name: 'Other Org'});
    for (const org of [organization, other]) {
      MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/projects/`,
        body: [],
      });
    }

    const pathname = '/settings/account/notifications/alerts/';
    const {router} = render(
      <NotificationSettingsByEntity
        organizations={[organization, other]}
        notificationType="alerts"
        notificationOptions={[]}
        handleRemoveNotificationOption={jest.fn()}
        handleAddNotificationOption={jest.fn()}
        handleEditNotificationOption={jest.fn()}
        entityType="project"
      />,
      {
        initialRouterConfig: {
          location: {
            pathname: `${pathname}?organizationId=${organization.id}&referrer=email#projects`,
          },
        },
      }
    );

    await selectEvent.select(await screen.findByText(organization.name), other.name);

    await waitFor(() => {
      expect(router.location).toMatchObject({
        pathname,
        query: {organizationId: other.id, referrer: 'email'},
        hash: '#projects',
      });
    });
    expect(router.historyAction).toBe('REPLACE');
  });

  it('should load from the organization region', async () => {
    const organization = OrganizationFixture();
    const deOrg = OrganizationFixture({
      id: '2',
      slug: 'de-org',
      name: 'de org',
      links: {
        organizationUrl: 'https://de-org.sentry.io',
        regionUrl: 'https://de.sentry.io',
      },
    });
    ConfigStore.set('customerDomain', {
      ...ConfigStore.get('customerDomain')!,
      subdomain: deOrg.slug,
    });
    const projectsMock = MockApiClient.addMockResponse({
      url: `/organizations/${deOrg.slug}/projects/`,
      method: 'GET',
      body: [ProjectFixture({organization: deOrg})],
      match: [
        function (_url: string, options: Record<string, any>) {
          return options.host === 'https://de.sentry.io';
        },
      ],
    });

    render(
      <NotificationSettingsByEntity
        organizations={[organization, deOrg]}
        notificationType="alerts"
        notificationOptions={[]}
        handleRemoveNotificationOption={jest.fn()}
        handleAddNotificationOption={jest.fn()}
        handleEditNotificationOption={jest.fn()}
        entityType={'project' as const}
      />
    );
    expect(await screen.findByText(deOrg.name)).toBeInTheDocument();
    expect(projectsMock).toHaveBeenCalledTimes(1);
  });
});
