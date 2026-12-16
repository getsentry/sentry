import {isValidElement} from 'react';
import {Outlet} from 'react-router';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {DetailedProjectFixture} from 'sentry-fixture/project';

import {
  fireEvent,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';
import {selectEvent} from 'sentry-test/selectEvent';

import {toast} from '@sentry/scraps/toast';

import {removePageFiltersStorage} from 'sentry/components/pageFilters/persistence';
import {ConfigStore} from 'sentry/stores/configStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {ProjectRouteProvider} from 'sentry/views/projects/projectRouteContext';
import ProjectGeneralSettingsContainer, {
  ProjectGeneralSettings,
} from 'sentry/views/settings/projectGeneralSettings';

jest.mock('sentry/components/pageFilters/persistence');

function getField(role: string, name: string) {
  return screen.getByRole(role, {name});
}

describe('projectGeneralSettings', () => {
  const organization = OrganizationFixture();
  const project = DetailedProjectFixture({
    subjectPrefix: '[my-org]',
    resolveAge: 48,
    allowedDomains: ['example.com', 'https://example.com'],
    scrapeJavaScript: true,
    securityToken: 'security-token',
    securityTokenHeader: 'x-security-header',
    verifySSL: true,
  });
  let putMock: jest.Mock;
  const mockOnChangeSlug = jest.fn();
  const initialCustomerDomain = ConfigStore.get('customerDomain');

  const initialRouterConfig = {
    location: {pathname: `/settings/${organization.slug}/projects/${project.slug}/`},
    route: '/settings/:orgId/projects/:projectId/',
  };

  beforeEach(() => {
    jest.spyOn(toast, 'error').mockClear();
    jest.spyOn(toast, 'success').mockClear();
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/`,
      method: 'GET',
      body: project,
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/environments/`,
      method: 'GET',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/users/`,
      method: 'GET',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/repo/`,
      method: 'GET',
      body: [],
    });
    mockOnChangeSlug.mockClear();
  });

  afterEach(() => {
    ConfigStore.set('customerDomain', initialCustomerDomain);
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
  });

  it('renders form fields', async () => {
    render(
      <ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />,

      {organization, initialRouterConfig}
    );

    expect(await screen.findByRole('textbox', {name: 'Slug'})).toHaveValue(
      'project-slug'
    );
    expect(screen.getByRole('textbox', {name: 'Subject Prefix'})).toHaveValue('[my-org]');

    // Step 19 of the auto resolve slider equates to 48 hours. This is
    // different from thee actual field value (which will be 48)
    expect(getField('slider', 'Auto Resolve')).toHaveValue('19');

    expect(getField('textbox', 'Allowed Domains')).toHaveValue(
      'example.com\nhttps://example.com'
    );
    expect(getField('checkbox', 'Enable JavaScript source fetching')).toBeChecked();
    expect(getField('textbox', 'Security Token')).toHaveValue('security-token');
    expect(getField('textbox', 'Security Token Header')).toHaveValue('x-security-header');
    expect(getField('checkbox', 'Verify TLS/SSL')).toBeChecked();
  });

  it('saves an Allowed Domains change on blur', async () => {
    putMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/`,
      method: 'PUT',
      body: project,
    });

    render(<ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />, {
      organization,
      initialRouterConfig,
    });

    const allowedDomainsInput = await screen.findByRole('textbox', {
      name: 'Allowed Domains',
    });

    await userEvent.clear(allowedDomainsInput);
    await userEvent.type(allowedDomainsInput, 'changed.com');
    await userEvent.tab();

    await waitFor(() => expect(putMock).toHaveBeenCalledTimes(1));

    expect(putMock).toHaveBeenCalledWith(
      `/projects/${organization.slug}/${project.slug}/`,
      expect.objectContaining({method: 'PUT', data: {allowedDomains: ['changed.com']}})
    );
  });

  it('confirms before disabling release auto-creation', async () => {
    putMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/`,
      method: 'PUT',
      body: {...project, enableAutoReleaseCreation: false},
    });

    render(<ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />, {
      organization,
      initialRouterConfig,
    });

    const toggle = await screen.findByRole('checkbox', {
      name: 'Enable release auto-creation from telemetry',
    });
    expect(toggle).toBeChecked();

    await userEvent.click(toggle);

    // A confirmation modal must appear before the change is persisted.
    renderGlobalModal();
    expect(putMock).not.toHaveBeenCalled();
    await userEvent.click(screen.getByTestId('confirm-button'));

    await waitFor(() =>
      expect(putMock).toHaveBeenCalledWith(
        `/projects/${organization.slug}/${project.slug}/`,
        expect.objectContaining({method: 'PUT', data: {enableAutoReleaseCreation: false}})
      )
    );
  });

  it('disables scrapeJavaScript when equivalent org setting is false', async () => {
    const orgWithoutScrapeJavaScript = OrganizationFixture({scrapeJavaScript: false});

    render(<ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />, {
      organization: orgWithoutScrapeJavaScript,
      initialRouterConfig,
    });

    expect(
      await screen.findByRole('checkbox', {name: 'Enable JavaScript source fetching'})
    ).toBeDisabled();
    expect(
      screen.getByRole('checkbox', {name: 'Enable JavaScript source fetching'})
    ).not.toBeChecked();
  });

  it('project admins can remove project', async () => {
    const deleteMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/`,
      method: 'DELETE',
    });

    const {router} = render(
      <ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />,
      {
        organization,
        initialRouterConfig: {
          location: {pathname: `/${project.slug}/`},
          route: '/:projectId/',
        },
      }
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Remove Project'}));

    // Click confirmation button
    renderGlobalModal();
    await userEvent.click(screen.getByTestId('confirm-button'));

    expect(deleteMock).toHaveBeenCalled();
    expect(removePageFiltersStorage).toHaveBeenCalledWith('org-slug');
    expect(router.location.pathname).toBe('/settings/org-slug/projects/');
  });

  it('project admins can transfer project', async () => {
    const deleteMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/transfer/`,
      method: 'POST',
    });

    render(<ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />, {
      organization,
      initialRouterConfig,
    });

    renderGlobalModal();
    await userEvent.click(await screen.findByRole('button', {name: 'Transfer Project'}));
    await userEvent.type(getField('textbox', 'Organization Owner'), 'billy@sentry.io');
    await userEvent.click(screen.getByRole('button', {name: 'Transfer project'}));

    await waitFor(() =>
      expect(deleteMock).toHaveBeenCalledWith(
        `/projects/${organization.slug}/${project.slug}/transfer/`,
        expect.objectContaining({method: 'POST', data: {email: 'billy@sentry.io'}})
      )
    );

    expect(toast.success).toHaveBeenCalled();
  });

  it.each(['', 'invalid-email'])('rejects invalid transfer email %j', async email => {
    const transferMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/transfer/`,
      method: 'POST',
    });

    render(<ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />, {
      organization,
      initialRouterConfig,
    });

    renderGlobalModal();
    await userEvent.click(await screen.findByRole('button', {name: 'Transfer Project'}));
    if (email) {
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Organization Owner'}),
        email
      );
    }
    await userEvent.click(screen.getByRole('button', {name: 'Transfer project'}));

    expect(await screen.findByText('Enter a valid email address')).toBeInTheDocument();
    expect(transferMock).not.toHaveBeenCalled();
  });

  it('handles errors on transfer project', async () => {
    const deleteMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/transfer/`,
      method: 'POST',
      statusCode: 400,
      body: {detail: 'An organization owner could not be found'},
    });

    render(<ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />, {
      organization,
      initialRouterConfig,
    });

    renderGlobalModal();
    await userEvent.click(await screen.findByRole('button', {name: 'Transfer Project'}));
    await userEvent.type(getField('textbox', 'Organization Owner'), 'billy@sentry.io');
    await userEvent.click(screen.getByRole('button', {name: 'Transfer project'}));

    await waitFor(() => expect(deleteMock).toHaveBeenCalled());

    expect(toast.success).not.toHaveBeenCalled();
    expect(toast.error).toHaveBeenCalled();

    // Check the error message
    const errorMessage = jest.mocked(toast.error).mock.calls[0]![0];
    if (!isValidElement(errorMessage)) {
      throw new Error('Expected toast.error to be called with a React element');
    }
    const {container} = render(errorMessage);
    expect(container).toHaveTextContent(
      'Error transferring project-slug. An organization owner could not be found'
    );
  });

  it('displays transfer/remove message for non-admins', async () => {
    const nonAdminOrg = OrganizationFixture({access: ['org:read']});

    render(<ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />, {
      organization: nonAdminOrg,
      initialRouterConfig,
    });

    expect(
      await screen.findByText(
        'You do not have the required permission to remove this project.'
      )
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'You do not have the required permission to transfer this project.'
      )
    ).toBeInTheDocument();
  });

  it('disables the form for users without write permissions', async () => {
    const readOnlyOrg = OrganizationFixture({access: ['org:read']});

    render(<ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />, {
      organization: readOnlyOrg,
      initialRouterConfig,
    });

    // no textboxes are enabled
    screen.queryAllByRole('textbox').forEach(textbox => expect(textbox).toBeDisabled());

    expect(await screen.findByTestId('project-permission-alert')).toBeInTheDocument();
    expect(
      screen.getByText('You do not have permission to view this token.')
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('textbox', {name: 'Security Token'})
    ).not.toBeInTheDocument();
  });

  it('shows a protected token when the API omits its value', async () => {
    render(
      <ProjectGeneralSettings
        project={{...project, securityToken: undefined}}
        onChangeSlug={mockOnChangeSlug}
      />,
      {organization, initialRouterConfig}
    );

    expect(
      await screen.findByText('You do not have permission to view this token.')
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('textbox', {name: 'Security Token'})
    ).not.toBeInTheDocument();
  });

  it('keeps an explicitly empty security token editable', async () => {
    render(
      <ProjectGeneralSettings
        project={{...project, securityToken: ''}}
        onChangeSlug={mockOnChangeSlug}
      />,
      {organization, initialRouterConfig}
    );

    const input = await screen.findByRole('textbox', {name: 'Security Token'});
    expect(input).toBeEnabled();
    expect(input).toHaveValue('');
  });

  it('changing project platform updates ProjectsStore', async () => {
    ProjectsStore.loadInitialData([project]);

    putMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/`,
      method: 'PUT',
      body: {...project, platform: 'javascript'},
    });

    render(
      <ProjectRouteProvider projectSlug={project.slug}>
        <ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />
      </ProjectRouteProvider>,
      {organization, initialRouterConfig}
    );

    const platformSelect = await screen.findByRole('combobox', {name: 'Platform'});
    await selectEvent.select(platformSelect, ['React']);

    expect(putMock).toHaveBeenCalled();

    // updates ProjectsStore
    expect(ProjectsStore.getById('2')!.platform).toBe('javascript');
  });

  it.each([false, true])(
    'replaces the settings URL and updates ProjectsStore after a slug change (customer domain: %s)',
    async customerDomain => {
      ConfigStore.set(
        'customerDomain',
        customerDomain
          ? {
              subdomain: organization.slug,
              organizationUrl: `https://${organization.slug}.sentry.io`,
              sentryUrl: 'https://sentry.io',
            }
          : null
      );
      const projectSettingsPath = customerDomain
        ? '/settings/projects/'
        : `/settings/${organization.slug}/projects/`;
      ProjectsStore.loadInitialData([project]);
      putMock = MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/${project.slug}/`,
        method: 'PUT',
        body: {...project, slug: 'new-project'},
      });

      const {router} = render(<Outlet context={{project}} />, {
        organization,
        initialRouterConfig: {
          route: customerDomain
            ? '/settings/projects/:projectId/'
            : initialRouterConfig.route,
          location: {
            pathname: `${projectSettingsPath}${project.slug}/?q=${project.slug}#project-details`,
          },
          children: [{index: true, element: <ProjectGeneralSettingsContainer />}],
        },
      });

      const slugInput = await screen.findByRole('textbox', {name: 'Slug'});
      await userEvent.clear(slugInput);
      await userEvent.type(slugInput, 'New Project');

      expect(putMock).not.toHaveBeenCalled();
      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      await waitFor(() =>
        expect(router.location).toMatchObject({
          pathname: `${projectSettingsPath}new-project/`,
          search: `?q=${project.slug}`,
          hash: '#project-details',
        })
      );
      expect(router.historyAction).toBe('REPLACE');
      expect(putMock).toHaveBeenCalledWith(
        `/projects/${organization.slug}/${project.slug}/`,
        expect.objectContaining({method: 'PUT', data: {slug: 'new-project'}})
      );
      expect(ProjectsStore.getById('2')!.slug).toBe('new-project');
    }
  );

  describe('Non-"save on blur" Field', () => {
    beforeEach(() => {
      ProjectsStore.loadInitialData([project]);

      putMock = MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/${project.slug}/`,
        method: 'PUT',
        body: {...project, slug: 'new-project'},
      });
    });

    function renderProjectGeneralSettings() {
      render(
        <ProjectRouteProvider projectSlug={project.slug}>
          <ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />
        </ProjectRouteProvider>,
        {organization, initialRouterConfig}
      );
    }

    it('can cancel unsaved changes for a field', async () => {
      renderProjectGeneralSettings();
      expect(screen.queryByRole('button', {name: 'Cancel'})).not.toBeInTheDocument();

      const autoResolveSlider = await screen.findByRole('slider', {name: 'Auto Resolve'});
      expect(autoResolveSlider).toHaveValue('19');

      // Change value
      fireEvent.change(autoResolveSlider, {target: {value: '12'}});
      expect(autoResolveSlider).toHaveValue('12');

      // Click cancel
      await userEvent.click(screen.getByRole('button', {name: 'Cancel'}));

      // Cancel row should disappear
      expect(screen.queryByRole('button', {name: 'Cancel'})).not.toBeInTheDocument();

      // Value should be reverted
      expect(autoResolveSlider).toHaveValue('19');

      // PUT should not be called
      expect(putMock).not.toHaveBeenCalled();
    });

    it('saves when value is changed and "Save" clicked', async () => {
      renderProjectGeneralSettings();
      expect(screen.queryByRole('button', {name: 'Save'})).not.toBeInTheDocument();

      const autoResolveSlider = await screen.findByRole('slider', {name: 'Auto Resolve'});
      expect(autoResolveSlider).toHaveValue('19');

      // Change value
      fireEvent.change(autoResolveSlider, {target: {value: '12'}});
      expect(autoResolveSlider).toHaveValue('12');

      // Should not have put mock called yet
      expect(putMock).not.toHaveBeenCalled();

      // Click "Save"
      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      // API endpoint should have been called
      await waitFor(() => {
        expect(putMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({data: {resolveAge: 12}})
        );
      });

      expect(screen.queryByRole('button', {name: 'Save'})).not.toBeInTheDocument();
    });
  });

  describe('Console Platform Access Control', () => {
    it('shows all platform options when all console platforms enabled', async () => {
      const orgWithGamingAccess = OrganizationFixture({
        enabledConsolePlatforms: ['nintendo-switch', 'playstation', 'xbox'],
      });

      const projectWithPlatform = DetailedProjectFixture();

      // Add project API mock for this specific org
      MockApiClient.addMockResponse({
        url: `/projects/${orgWithGamingAccess.slug}/${projectWithPlatform.slug}/`,
        method: 'GET',
        body: projectWithPlatform,
      });

      const routerConfig = {
        location: {
          pathname: `/settings/${orgWithGamingAccess.slug}/projects/${projectWithPlatform.slug}/`,
        },
        route: '/settings/:orgId/projects/:projectId/',
      };

      render(
        <ProjectGeneralSettings
          project={projectWithPlatform}
          onChangeSlug={mockOnChangeSlug}
        />,
        {organization: orgWithGamingAccess, initialRouterConfig: routerConfig}
      );

      const platformSelect = await screen.findByRole('combobox', {name: 'Platform'});
      await userEvent.click(platformSelect);

      // Should also show non-console platforms
      expect(screen.getByText('React')).toBeInTheDocument();

      // Should show console platforms
      expect(screen.getByText('PlayStation')).toBeInTheDocument();
      expect(screen.getByText('Xbox')).toBeInTheDocument();
      expect(screen.getByText('Nintendo Switch')).toBeInTheDocument();
    });

    it('shows only enabled console platforms', async () => {
      const orgWithoutGamingFeature = OrganizationFixture({
        enabledConsolePlatforms: ['nintendo-switch'], // only has nintendo access
      });
      const baseProject = DetailedProjectFixture();

      MockApiClient.addMockResponse({
        url: `/projects/${orgWithoutGamingFeature.slug}/${baseProject.slug}/`,
        method: 'GET',
        body: baseProject,
      });

      const routerConfig = {
        location: {
          pathname: `/settings/${orgWithoutGamingFeature.slug}/projects/${baseProject.slug}/`,
        },
        route: '/settings/:orgId/projects/:projectId/',
      };

      render(
        <ProjectGeneralSettings project={baseProject} onChangeSlug={mockOnChangeSlug} />,
        {organization: orgWithoutGamingFeature, initialRouterConfig: routerConfig}
      );

      const platformSelect = await screen.findByRole('combobox', {name: 'Platform'});
      await userEvent.click(platformSelect);

      // Should not show console platforms except nintendo
      expect(screen.queryByText('PlayStation')).not.toBeInTheDocument();
      expect(screen.queryByText('Xbox')).not.toBeInTheDocument();

      // Should show nintendo
      expect(screen.getByText('Nintendo Switch')).toBeInTheDocument();

      // Should still show non-console platforms
      expect(screen.getByText('React')).toBeInTheDocument();
    });
  });

  it('renders connected repositories panel', async () => {
    render(<ProjectGeneralSettings project={project} onChangeSlug={mockOnChangeSlug} />, {
      organization,
      initialRouterConfig,
    });

    expect(await screen.findByText('Connected Repositories')).toBeInTheDocument();
  });
});
