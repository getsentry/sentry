import {OrganizationFixture} from 'sentry-fixture/organization';
import {SentryAppFixture} from 'sentry-fixture/sentryApp';
import {SentryAppTokenFixture} from 'sentry-fixture/sentryAppToken';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  type RouterConfig,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {trackAnalytics} from 'sentry/utils/analytics';

import SentryApplicationDetails from './sentryApplicationDetails';

jest.mock('sentry/utils/analytics');

describe('Sentry Application Details', () => {
  let sentryApp: ReturnType<typeof SentryAppFixture>;
  let token: ReturnType<typeof SentryAppTokenFixture>;
  let createAppRequest: jest.Mock;
  let editAppRequest: jest.Mock;

  const maskedValue = '************oken';

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  describe('Creating a new public Sentry App', () => {
    const initialRouterConfig: RouterConfig = {
      location: {pathname: '/sentry-apps/new-public/'},
      route: '/sentry-apps/new-public/',
    };
    function renderComponent() {
      return render(<SentryApplicationDetails />, {initialRouterConfig});
    }

    beforeEach(() => {
      createAppRequest = MockApiClient.addMockResponse({
        url: '/sentry-apps/',
        method: 'POST',
        body: [],
      });
    });

    it('renders the fields for a new public app', () => {
      renderComponent();

      expect(
        screen.getByRole('checkbox', {name: 'Verify Installation'})
      ).toBeInTheDocument();

      expect(screen.getByRole('textbox', {name: 'Redirect URL'})).toBeInTheDocument();

      expect(screen.getByText('Permissions')).toBeInTheDocument();

      // new app starts off with no scopes selected
      expect(screen.getByRole('checkbox', {name: 'issue'})).not.toBeChecked();
      expect(screen.getByRole('checkbox', {name: 'error'})).not.toBeChecked();
      expect(screen.getByRole('checkbox', {name: 'comment'})).not.toBeChecked();

      expect(screen.queryByText('Logo')).not.toBeInTheDocument();
      expect(screen.queryByText('Small Icon')).not.toBeInTheDocument();
    });

    it('saves', async () => {
      renderComponent();

      // Paste instead of typing: every keystroke re-renders the whole form.
      await userEvent.click(screen.getByRole('textbox', {name: 'Name'}));
      await userEvent.paste('Test App');
      await userEvent.click(screen.getByRole('textbox', {name: 'Author'}));
      await userEvent.paste('Sentry');
      await userEvent.click(screen.getByRole('textbox', {name: 'Webhook URL'}));
      await userEvent.paste('https://webhook.com');
      await userEvent.click(screen.getByRole('textbox', {name: 'Redirect URL'}));
      await userEvent.paste('https://webhook.com/setup');

      await userEvent.click(screen.getByRole('textbox', {name: 'Schema'}));
      await userEvent.paste('{}');
      await userEvent.click(screen.getByRole('checkbox', {name: 'Alert Action'}));

      await selectEvent.select(screen.getByRole('combobox', {name: 'Member'}), 'Admin');
      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Issue & Event'}),
        'Admin'
      );
      await userEvent.click(
        screen.getByRole('checkbox', {name: 'Continuous Integration (CI)'})
      );

      await userEvent.click(screen.getByRole('checkbox', {name: 'issue'}));

      await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

      const data = {
        name: 'Test App',
        author: 'Sentry',
        organization: OrganizationFixture().slug,
        redirectUrl: 'https://webhook.com/setup',
        webhookUrl: 'https://webhook.com',
        scopes: expect.arrayContaining([
          'member:read',
          'member:admin',
          'event:read',
          'event:admin',
          'org:ci',
        ]),
        events: [
          'issue.created',
          'issue.resolved',
          'issue.assigned',
          'issue.ignored',
          'issue.unresolved',
        ],
        isInternal: false,
        verifyInstall: true,
        isAlertable: true,
        allowedOrigins: [],
        webhookHeaders: [],
        schema: {},
        overview: '',
      };

      expect(createAppRequest).toHaveBeenCalledWith(
        '/sentry-apps/',
        expect.objectContaining({data, method: 'POST'})
      );
    });

    it('saves webhook headers', async () => {
      render(<SentryApplicationDetails />, {initialRouterConfig});

      await userEvent.click(screen.getByRole('textbox', {name: 'Name'}));
      await userEvent.paste('Test App');
      await userEvent.click(screen.getByRole('textbox', {name: 'Author'}));
      await userEvent.paste('Sentry');
      await userEvent.click(screen.getByRole('textbox', {name: 'Webhook URL'}));
      await userEvent.paste('https://webhook.com');
      await userEvent.click(screen.getByRole('textbox', {name: 'Webhook Headers'}));
      await userEvent.paste('X-Example: value');

      await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

      expect(createAppRequest).toHaveBeenCalledWith(
        '/sentry-apps/',
        expect.objectContaining({
          data: expect.objectContaining({webhookHeaders: ['X-Example: value']}),
          method: 'POST',
        })
      );
    });
  });

  describe('Creating a new internal Sentry App', () => {
    const initialRouterConfig: RouterConfig = {
      location: {pathname: '/sentry-apps/new-internal/'},
      route: '/sentry-apps/new-internal/',
    };
    function renderComponent() {
      return render(<SentryApplicationDetails />, {initialRouterConfig});
    }

    it('renders the fields for a new internal app', () => {
      renderComponent();

      expect(screen.queryByText('Logo')).not.toBeInTheDocument();
      expect(screen.queryByText('Small Icon')).not.toBeInTheDocument();

      expect(
        screen.queryByRole('checkbox', {name: 'Verify Installation'})
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole('textbox', {name: 'Redirect URL'})
      ).not.toBeInTheDocument();
    });

    it('disables the alert action switch until a webhook URL is set', async () => {
      renderComponent();

      expect(screen.getByRole('checkbox', {name: 'Alert Action'})).toBeDisabled();

      await userEvent.click(screen.getByRole('textbox', {name: 'Webhook URL'}));
      await userEvent.paste('https://example.com');
      expect(screen.getByRole('checkbox', {name: 'Alert Action'})).toBeEnabled();

      await userEvent.clear(screen.getByRole('textbox', {name: 'Webhook URL'}));
      expect(screen.getByRole('checkbox', {name: 'Alert Action'})).toBeDisabled();
    });

    it('requires a webhook URL to save enabled subscriptions', async () => {
      createAppRequest = MockApiClient.addMockResponse({
        url: '/sentry-apps/',
        method: 'POST',
        body: [],
      });

      renderComponent();

      await userEvent.click(screen.getByRole('textbox', {name: 'Name'}));
      await userEvent.paste('Test App');
      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Issue & Event'}),
        'Read'
      );
      await userEvent.click(screen.getByRole('checkbox', {name: 'issue'}));
      await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

      expect(
        await screen.findByText('This field is required when webhook events are enabled')
      ).toBeInTheDocument();
      expect(createAppRequest).not.toHaveBeenCalled();
    });

    it('notes the payload transform when the URL fires a Claude routine', async () => {
      render(<SentryApplicationDetails />, {initialRouterConfig});

      const webhookInput = screen.getByRole('textbox', {name: 'Webhook URL'});
      await userEvent.click(webhookInput);
      await userEvent.paste(
        'https://api.anthropic.com/v1/claude_code/routines/trig_123/fire'
      );

      await userEvent.hover(screen.getByText('Claude routine'));
      expect(
        await screen.findByText(/automatically format your webhook payloads/)
      ).toBeInTheDocument();

      // Clicking puts the caret at the end, so this appends to the URL.
      await userEvent.click(webhookInput);
      await userEvent.paste('/extra');
      expect(screen.queryByText('Claude routine')).not.toBeInTheDocument();
    });

    describe('with a creation template', () => {
      const templateRouterConfig: RouterConfig = {
        location: {
          pathname: '/settings/org-slug/developer-settings/new-internal/',
          query: {template: 'claude-routine', referrer: 'test_referrer'},
        },
        route: '/settings/:orgId/developer-settings/new-internal/',
      };
      const organization = OrganizationFixture();

      it('prefills the form and renders only the template fields', async () => {
        render(<SentryApplicationDetails />, {
          initialRouterConfig: templateRouterConfig,
          organization,
        });

        expect(screen.getByText('Trigger a Claude routine')).toBeInTheDocument();
        expect(screen.getByRole('textbox', {name: 'Name'})).toHaveValue('Claude Routine');
        expect(screen.getByRole('textbox', {name: 'Routine Token'})).toHaveValue('');
        expect(
          screen.getByRole('button', {name: 'Copy a starter prompt'})
        ).toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'Permissions'})).toHaveAttribute(
          'aria-expanded',
          'false'
        );
        expect(screen.getByRole('button', {name: 'Webhooks'})).toHaveAttribute(
          'aria-expanded',
          'false'
        );

        expect(
          screen.queryByRole('checkbox', {name: 'Alert Action'})
        ).not.toBeInTheDocument();
        expect(screen.queryByRole('textbox', {name: 'Schema'})).not.toBeInTheDocument();
        expect(screen.queryByRole('textbox', {name: 'Overview'})).not.toBeInTheDocument();
        expect(
          screen.queryByRole('textbox', {name: 'Authorized JavaScript Origins'})
        ).not.toBeInTheDocument();
        // The raw headers textarea is replaced by the token input.
        expect(
          screen.queryByRole('textbox', {name: 'Webhook Headers'})
        ).not.toBeInTheDocument();

        await userEvent.click(screen.getByRole('button', {name: 'Webhooks'}));

        expect(screen.getByRole('checkbox', {name: 'issue'})).toBeEnabled();
        expect(screen.getByRole('checkbox', {name: 'issue'})).toBePartiallyChecked();
        expect(screen.getByRole('checkbox', {name: 'issue.created'})).toBeChecked();

        expect(trackAnalytics).toHaveBeenCalledWith(
          'integrations.sentry_app_template_applied',
          expect.objectContaining({template: 'claude-routine', referrer: 'test_referrer'})
        );
      });

      it('saves the composed integration', async () => {
        createAppRequest = MockApiClient.addMockResponse({
          url: '/sentry-apps/',
          method: 'POST',
          body: [],
        });

        render(<SentryApplicationDetails />, {
          initialRouterConfig: templateRouterConfig,
          organization,
        });

        await userEvent.click(
          screen.getByRole('textbox', {name: 'Anthropic Routine URL'})
        );
        await userEvent.paste(
          'https://api.anthropic.com/v1/claude_code/routines/trig_123/fire'
        );
        await userEvent.click(screen.getByRole('textbox', {name: 'Routine Token'}));
        await userEvent.paste('sk-ant-oat01-test');
        await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

        expect(createAppRequest).toHaveBeenCalledWith(
          '/sentry-apps/',
          expect.objectContaining({
            method: 'POST',
            data: expect.objectContaining({
              name: 'Claude Routine',
              webhookUrl:
                'https://api.anthropic.com/v1/claude_code/routines/trig_123/fire',
              webhookHeaders: [
                'Authorization: Bearer sk-ant-oat01-test',
                'anthropic-version: 2023-06-01',
                'anthropic-beta: experimental-cc-routine-2026-04-01',
              ],
              events: ['issue.created'],
              scopes: ['event:read', 'event:write'],
              isAlertable: true,
              overview: '',
            }),
          })
        );
      });

      it('expands the permissions panel for permission errors', async () => {
        MockApiClient.addMockResponse({
          url: '/sentry-apps/',
          method: 'POST',
          statusCode: 400,
          body: {
            scopes: [
              "Requested permission of event:write exceeds requester's permission.",
            ],
          },
        });

        render(<SentryApplicationDetails />, {
          initialRouterConfig: templateRouterConfig,
          organization,
        });

        await userEvent.click(
          screen.getByRole('textbox', {name: 'Anthropic Routine URL'})
        );
        await userEvent.paste(
          'https://api.anthropic.com/v1/claude_code/routines/trig_123/fire'
        );
        await userEvent.click(screen.getByRole('textbox', {name: 'Routine Token'}));
        await userEvent.paste('sk-ant-oat01-test');
        await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

        expect(
          await screen.findByText(
            "Requested permission of event:write exceeds requester's permission."
          )
        ).toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'Permissions'})).toHaveAttribute(
          'aria-expanded',
          'true'
        );
        expect(screen.getByRole('combobox', {name: 'Issue & Event'})).toBeInvalid();
      });

      it('requires the routine URL', async () => {
        createAppRequest = MockApiClient.addMockResponse({
          url: '/sentry-apps/',
          method: 'POST',
          body: [],
        });

        render(<SentryApplicationDetails />, {
          initialRouterConfig: templateRouterConfig,
          organization,
        });

        await userEvent.click(screen.getByRole('textbox', {name: 'Routine Token'}));
        await userEvent.paste('sk-ant-oat01-test');
        await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

        expect(await screen.findByText('This field is required')).toBeInTheDocument();
        expect(createAppRequest).not.toHaveBeenCalled();
      });

      it('rejects a non-routine URL', async () => {
        createAppRequest = MockApiClient.addMockResponse({
          url: '/sentry-apps/',
          method: 'POST',
          body: [],
        });

        render(<SentryApplicationDetails />, {
          initialRouterConfig: templateRouterConfig,
          organization,
        });

        await userEvent.click(
          screen.getByRole('textbox', {name: 'Anthropic Routine URL'})
        );
        await userEvent.paste('https://example.com/webhook');
        await userEvent.click(screen.getByRole('textbox', {name: 'Routine Token'}));
        await userEvent.paste('sk-ant-oat01-test');
        await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

        expect(
          await screen.findByText(
            'Enter the fire URL from the API trigger settings of the routine'
          )
        ).toBeInTheDocument();
        expect(createAppRequest).not.toHaveBeenCalled();
      });

      it('requires the routine token', async () => {
        createAppRequest = MockApiClient.addMockResponse({
          url: '/sentry-apps/',
          method: 'POST',
          body: [],
        });

        render(<SentryApplicationDetails />, {
          initialRouterConfig: templateRouterConfig,
          organization,
        });

        await userEvent.click(
          screen.getByRole('textbox', {name: 'Anthropic Routine URL'})
        );
        await userEvent.paste(
          'https://api.anthropic.com/v1/claude_code/routines/trig_123/fire'
        );
        await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

        expect(await screen.findByText('This field is required')).toBeInTheDocument();
        expect(createAppRequest).not.toHaveBeenCalled();
      });

      it('returns to a blank form from the template header', async () => {
        const {router} = render(<SentryApplicationDetails />, {
          initialRouterConfig: templateRouterConfig,
          organization,
        });

        await userEvent.click(
          screen.getByRole('link', {name: 'Start from a blank integration instead'})
        );

        expect(screen.getByRole('textbox', {name: 'Name'})).toHaveValue('');
        expect(screen.queryByText('Trigger a Claude routine')).not.toBeInTheDocument();
        expect(router.location.pathname).toBe(
          '/settings/org-slug/developer-settings/new-internal/'
        );
        expect(router.location.query).toEqual({referrer: 'test_referrer'});
      });
    });
  });

  describe('Renders public app', () => {
    const initialRouterConfig: RouterConfig = {
      location: {pathname: '/sentry-apps/sample-app/'},
      route: '/sentry-apps/:appSlug/',
    };
    function renderComponent() {
      return render(<SentryApplicationDetails />, {initialRouterConfig});
    }

    beforeEach(() => {
      sentryApp = SentryAppFixture();
      sentryApp.events = ['issue'];

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/api-tokens/`,
        body: [],
      });
    });

    it('renders the fields and credentials for a public app', async () => {
      renderComponent();

      await screen.findByRole('button', {name: 'Save Changes'});
      expect(screen.getByText('Logo')).toBeInTheDocument();
      expect(screen.getByText('Small Icon')).toBeInTheDocument();

      expect(
        screen.getByRole('checkbox', {name: 'Verify Installation'})
      ).toBeInTheDocument();
      expect(screen.getByRole('textbox', {name: 'Redirect URL'})).toBeInTheDocument();

      expect(screen.getByRole('textbox', {name: 'Client ID'})).toBeInTheDocument();
      expect(screen.getByRole('textbox', {name: 'Client Secret'})).toBeInTheDocument();

      await selectEvent.openMenu(screen.getByRole('combobox', {name: 'Project'}));
      expect(screen.getByRole('option', {name: 'Read'})).toHaveAttribute(
        'aria-selected',
        'true'
      );
    });

    it('prefills webhook headers from the app', async () => {
      sentryApp.webhookHeaders = ['X-Example: value', 'Another-Header: thing'];
      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });

      render(<SentryApplicationDetails />, {initialRouterConfig});

      expect(await screen.findByRole('textbox', {name: 'Webhook Headers'})).toHaveValue(
        'X-Example: value\nAnother-Header: thing'
      );
    });
  });

  describe('Renders for internal apps', () => {
    const initialRouterConfig: RouterConfig = {
      location: {pathname: '/sentry-apps/sample-app/'},
      route: '/sentry-apps/:appSlug/',
    };
    function renderComponent() {
      return render(<SentryApplicationDetails />, {initialRouterConfig});
    }

    beforeEach(() => {
      sentryApp = SentryAppFixture({
        status: 'internal',
        // Internal integrations are created without an author.
        author: null,
      });
      token = SentryAppTokenFixture();
      sentryApp.events = ['issue'];

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/api-tokens/`,
        body: [token],
      });
    });

    it('saves without an author', async () => {
      editAppRequest = MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        method: 'PUT',
        body: [],
      });

      renderComponent();

      await userEvent.click(await screen.findByRole('button', {name: 'Save Changes'}));

      await waitFor(() => {
        expect(editAppRequest).toHaveBeenCalledWith(
          `/sentry-apps/${sentryApp.slug}/`,
          expect.objectContaining({
            method: 'PUT',
            data: expect.objectContaining({author: null}),
          })
        );
      });
    });

    it('renders the fields, tokens and client secret for an internal app', async () => {
      renderComponent();

      await screen.findByRole('button', {name: 'Save Changes'});
      expect(
        screen.queryByRole('checkbox', {name: 'Verify Installation'})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('textbox', {name: 'Redirect URL'})
      ).not.toBeInTheDocument();

      expect(screen.getByText('Logo')).toBeInTheDocument();
      expect(screen.getByText('Small Icon')).toBeInTheDocument();

      expect(screen.getByLabelText('Token preview')).toHaveTextContent('oken');

      expect(screen.queryByRole('textbox', {name: 'Client ID'})).not.toBeInTheDocument();
      expect(screen.getByRole('textbox', {name: 'Client Secret'})).toBeInTheDocument();
    });
  });

  describe('Renders masked values', () => {
    const initialRouterConfig: RouterConfig = {
      location: {pathname: '/sentry-apps/sample-app/'},
      route: '/sentry-apps/:appSlug/',
    };
    function renderComponent() {
      return render(<SentryApplicationDetails />, {initialRouterConfig});
    }

    beforeEach(() => {
      sentryApp = SentryAppFixture({status: 'internal', clientSecret: maskedValue});
      token = SentryAppTokenFixture({token: maskedValue, refreshToken: maskedValue});
      sentryApp.events = ['issue'];

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/api-tokens/`,
        body: [token],
      });
    });

    it('shows masked tokens and clientSecret', async () => {
      renderComponent();

      await screen.findByRole('button', {name: 'Save Changes'});
      expect(screen.getByLabelText('Token preview')).toHaveTextContent(maskedValue);
      expect(screen.getByRole('textbox', {name: 'Client Secret'})).toHaveValue(
        maskedValue
      );
    });
  });

  describe('Editing internal app tokens', () => {
    const initialRouterConfig: RouterConfig = {
      location: {pathname: '/sentry-apps/sample-app/'},
      route: '/sentry-apps/:appSlug/',
    };
    function renderComponent() {
      return render(<SentryApplicationDetails />, {initialRouterConfig});
    }

    beforeEach(() => {
      sentryApp = SentryAppFixture({status: 'internal', isAlertable: true});
      token = SentryAppTokenFixture();
      sentryApp.events = ['issue'];

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/api-tokens/`,
        body: [token],
      });
    });

    it('adding token to list', async () => {
      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/api-tokens/`,
        method: 'POST',
        body: [
          SentryAppTokenFixture({
            token: '192847129',
            dateCreated: '2018-01-02T18:10:26Z',
            id: '214',
          }),
        ],
      });

      renderComponent();
      renderGlobalModal();

      await screen.findByRole('button', {name: 'Save Changes'});
      expect(screen.queryByLabelText('Generated token')).not.toBeInTheDocument();
      expect(screen.getAllByLabelText('Token preview')).toHaveLength(1);

      await userEvent.click(screen.getByRole('button', {name: 'New Token'}));

      await waitFor(() => {
        expect(screen.getAllByLabelText('Token preview')).toHaveLength(1);
      });
      await waitFor(() => {
        expect(screen.getAllByLabelText('Generated token')).toHaveLength(1);
      });
    });

    it('disables the new token button when user lacks org:write', async () => {
      const organization = OrganizationFixture({access: ['org:read']});
      render(<SentryApplicationDetails />, {initialRouterConfig, organization});

      const button = await screen.findByRole('button', {name: 'New Token'});
      expect(button).toBeDisabled();
    });

    it('removing token from list', async () => {
      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/api-tokens/${token.id}/`,
        method: 'DELETE',
        body: {},
      });

      renderComponent();
      renderGlobalModal();
      await screen.findByRole('button', {name: 'Save Changes'});
      await userEvent.click(screen.getByRole('button', {name: 'Revoke'}));
      // Confirm modal
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
      expect(
        await screen.findByText("You haven't created any authentication tokens yet.")
      ).toBeInTheDocument();
    });

    it('removing webhookURL unsets isAlertable and changes webhookDisabled to true', async () => {
      renderComponent();
      await screen.findByRole('button', {name: 'Save Changes'});
      expect(screen.getByRole('checkbox', {name: 'Alert Action'})).toBeChecked();
      await userEvent.clear(screen.getByRole('textbox', {name: 'Webhook URL'}));
      expect(screen.getByRole('checkbox', {name: 'Alert Action'})).not.toBeChecked();
    });
  });

  describe('Editing an existing public Sentry App', () => {
    const initialRouterConfig: RouterConfig = {
      location: {pathname: '/sentry-apps/sample-app/'},
      route: '/sentry-apps/:appSlug/',
    };
    function renderComponent() {
      return render(<SentryApplicationDetails />, {initialRouterConfig});
    }

    beforeEach(() => {
      sentryApp = SentryAppFixture();
      sentryApp.events = ['issue'];
      sentryApp.webhookEvents = [
        'issue.created',
        'issue.resolved',
        'issue.assigned',
        'issue.ignored',
        'issue.unresolved',
      ];
      sentryApp.scopes = ['project:read', 'event:read'];

      editAppRequest = MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        method: 'PUT',
        body: [],
      });

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/api-tokens/`,
        body: [],
      });
    });

    it('updates app with correct data', async () => {
      renderComponent();
      await screen.findByRole('button', {name: 'Save Changes'});
      // clear() leaves the emptied field focused for the paste.
      await userEvent.clear(screen.getByRole('textbox', {name: 'Redirect URL'}));
      await userEvent.paste('https://hello.com/');

      await userEvent.click(screen.getByRole('textbox', {name: 'Schema'}));
      await userEvent.paste('{}');

      await userEvent.click(screen.getByRole('checkbox', {name: 'issue'}));

      await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

      expect(editAppRequest).toHaveBeenCalledWith(
        `/sentry-apps/${sentryApp.slug}/`,
        expect.objectContaining({
          data: expect.objectContaining({redirectUrl: 'https://hello.com/', events: []}),
          method: 'PUT',
        })
      );
    });

    it('shows the saved permissions', async () => {
      sentryApp.scopes = ['project:read', 'project:releases', 'org:ci'];
      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });
      renderComponent();

      await selectEvent.openMenu(await screen.findByRole('combobox', {name: 'Project'}));
      expect(screen.getByRole('option', {name: 'Read'})).toHaveAttribute(
        'aria-selected',
        'true'
      );
      await userEvent.keyboard('{Escape}');
      expect(
        screen.getByRole('checkbox', {name: 'Continuous Integration (CI)'})
      ).toBeChecked();

      await selectEvent.openMenu(screen.getByRole('combobox', {name: 'Release'}));
      expect(screen.getAllByRole('option').map(option => option.textContent)).toEqual([
        'No Access',
        'Admin',
      ]);
      expect(screen.getByRole('option', {name: 'Admin'})).toHaveAttribute(
        'aria-selected',
        'true'
      );
    });

    it('warns only when the permissions are raised', async () => {
      renderComponent();
      const warning = /You are going to increase privileges for this integration/;

      await selectEvent.select(
        await screen.findByRole('combobox', {name: 'Project'}),
        'No Access'
      );
      expect(screen.queryByText(warning)).not.toBeInTheDocument();

      await selectEvent.select(screen.getByRole('combobox', {name: 'Member'}), 'Read');
      expect(screen.getByText(warning)).toBeInTheDocument();

      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Member'}),
        'No Access'
      );
      expect(screen.queryByText(warning)).not.toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('checkbox', {name: 'Continuous Integration (CI)'})
      );
      expect(screen.getByText(warning)).toBeInTheDocument();
    });

    it('submits the selected permissions as scopes', async () => {
      renderComponent();

      await selectEvent.select(
        await screen.findByRole('combobox', {name: 'Project'}),
        'Read & Write'
      );
      await selectEvent.select(screen.getByRole('combobox', {name: 'Team'}), 'Admin');
      await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

      await waitFor(() =>
        expect(editAppRequest).toHaveBeenCalledWith(
          `/sentry-apps/${sentryApp.slug}/`,
          expect.objectContaining({
            data: expect.objectContaining({
              scopes: [
                'project:read',
                'project:write',
                'team:read',
                'team:write',
                'team:admin',
                'event:read',
              ],
            }),
          })
        )
      );
    });

    it('locks the permissions of a published app', async () => {
      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: {...sentryApp, status: 'published'},
      });
      renderComponent();

      expect(await screen.findByRole('combobox', {name: 'Project'})).toBeDisabled();
      expect(screen.getByRole('combobox', {name: 'Organization'})).toBeDisabled();
      expect(
        screen.getByRole('checkbox', {name: 'Continuous Integration (CI)'})
      ).toBeDisabled();
    });

    it('strips events no longer backed by scopes on load, so saving succeeds', async () => {
      // Scopes can be reduced through the API without resubmitting events,
      // leaving a subscription the backend would reject on the next save.
      sentryApp.scopes = ['project:read'];
      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });

      renderComponent();
      await screen.findByRole('button', {name: 'Save Changes'});

      await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

      expect(editAppRequest).toHaveBeenCalledWith(
        `/sentry-apps/${sentryApp.slug}/`,
        expect.objectContaining({
          data: expect.objectContaining({events: []}),
          method: 'PUT',
        })
      );
    });

    it('submits with no-access for event subscription when permission is revoked', async () => {
      renderComponent();
      await screen.findByRole('button', {name: 'Save Changes'});
      await userEvent.click(screen.getByRole('checkbox', {name: 'issue'}));

      await userEvent.click(screen.getByRole('textbox', {name: 'Schema'}));
      await userEvent.paste('{}');

      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Issue & Event'}),
        'No Access'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

      expect(editAppRequest).toHaveBeenCalledWith(
        `/sentry-apps/${sentryApp.slug}/`,
        expect.objectContaining({
          data: expect.objectContaining({events: []}),
          method: 'PUT',
        })
      );
    });
  });

  describe('Deleting an existing Sentry App', () => {
    const initialRouterConfig: RouterConfig = {
      location: {pathname: '/sentry-apps/sample-app/'},
      route: '/sentry-apps/:appSlug/',
    };

    beforeEach(() => {
      sentryApp = SentryAppFixture();
      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/api-tokens/`,
        body: [],
      });
    });

    it('deletes the app after confirmation and returns to the list', async () => {
      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });
      const deleteRequest = MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        method: 'DELETE',
      });

      const organization = OrganizationFixture();
      const {router} = render(<SentryApplicationDetails />, {
        initialRouterConfig,
        organization,
      });
      renderGlobalModal();

      await userEvent.click(
        await screen.findByRole('button', {name: 'Delete Integration'})
      );
      await userEvent.click(
        await screen.findByRole('textbox', {name: /to confirm the deletion/})
      );
      await userEvent.paste(sentryApp.slug);
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      await waitFor(() => expect(deleteRequest).toHaveBeenCalledTimes(1));
      await waitFor(() =>
        expect(router.location.pathname).toBe(
          `/settings/${organization.slug}/developer-settings/`
        )
      );
      expect(router.location.query).toEqual({type: 'public'});
    });

    it('disables delete for published apps', async () => {
      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: {...sentryApp, status: 'published'},
      });

      render(<SentryApplicationDetails />, {initialRouterConfig});

      expect(
        await screen.findByRole('button', {name: 'Delete Integration'})
      ).toHaveAttribute('aria-disabled', 'true');
    });

    it('disables delete without org:admin', async () => {
      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });

      render(<SentryApplicationDetails />, {
        initialRouterConfig,
        organization: OrganizationFixture({access: ['org:write']}),
      });

      expect(
        await screen.findByRole('button', {name: 'Delete Integration'})
      ).toHaveAttribute('aria-disabled', 'true');
    });
  });

  describe('Editing granular event subscriptions', () => {
    const initialRouterConfig: RouterConfig = {
      location: {pathname: '/sentry-apps/sample-app/'},
      route: '/sentry-apps/:appSlug/',
    };
    function renderComponent() {
      return render(<SentryApplicationDetails />, {initialRouterConfig});
    }

    beforeEach(() => {
      sentryApp = SentryAppFixture({
        events: ['issue'],
        webhookEvents: ['issue.created', 'issue.resolved'],
        scopes: ['project:read', 'event:read'],
      });

      editAppRequest = MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        method: 'PUT',
        body: [],
      });

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/api-tokens/`,
        body: [],
      });
    });

    it('seeds the checkboxes from webhookEvents and submits them exactly', async () => {
      renderComponent();
      await screen.findByRole('button', {name: 'Save Changes'});

      expect(screen.getByRole('checkbox', {name: 'issue'})).toBePartiallyChecked();
      expect(screen.getByRole('checkbox', {name: 'issue.created'})).toBeChecked();
      expect(screen.getByRole('checkbox', {name: 'issue.resolved'})).toBeChecked();
      expect(screen.getByRole('checkbox', {name: 'issue.assigned'})).not.toBeChecked();

      await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

      expect(editAppRequest).toHaveBeenCalledWith(
        `/sentry-apps/${sentryApp.slug}/`,
        expect.objectContaining({
          data: expect.objectContaining({events: ['issue.created', 'issue.resolved']}),
          method: 'PUT',
        })
      );
    });

    it('submits individual events after toggling', async () => {
      renderComponent();
      await screen.findByRole('button', {name: 'Save Changes'});

      await userEvent.click(screen.getByRole('checkbox', {name: 'issue.created'}));
      await userEvent.click(screen.getByRole('checkbox', {name: 'comment.created'}));

      await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

      expect(editAppRequest).toHaveBeenCalledWith(
        `/sentry-apps/${sentryApp.slug}/`,
        expect.objectContaining({
          data: expect.objectContaining({events: ['issue.resolved', 'comment.created']}),
          method: 'PUT',
        })
      );
    });

    it('maps the legacy issue.archived token to issue.ignored', async () => {
      sentryApp.webhookEvents = ['issue.archived'];
      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });

      renderComponent();
      await screen.findByRole('button', {name: 'Save Changes'});

      expect(screen.getByRole('checkbox', {name: 'issue.ignored'})).toBeChecked();

      await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

      expect(editAppRequest).toHaveBeenCalledWith(
        `/sentry-apps/${sentryApp.slug}/`,
        expect.objectContaining({
          data: expect.objectContaining({events: ['issue.ignored']}),
          method: 'PUT',
        })
      );
    });
  });

  describe('Editing an existing public Sentry App with a scope error', () => {
    const initialRouterConfig: RouterConfig = {
      location: {pathname: '/sentry-apps/sample-app/'},
      route: '/sentry-apps/:appSlug/',
    };
    function renderComponent() {
      return render(<SentryApplicationDetails />, {initialRouterConfig});
    }

    beforeEach(() => {
      sentryApp = SentryAppFixture();

      editAppRequest = MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        method: 'PUT',
        statusCode: 400,
        body: {
          scopes: [
            "Requested permission of member:write exceeds requester's permission. Please contact an administrator to make the requested change.",
            "Requested permission of member:admin exceeds requester's permission. Please contact an administrator to make the requested change.",
            "Requested permission of org:ci exceeds requester's permission. Please contact an administrator to make the requested change.",
          ],
        },
      });

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/api-tokens/`,
        body: [],
      });
    });

    it('renders the errors on the matching permissions', async () => {
      renderComponent();
      await screen.findByRole('button', {name: 'Save Changes'});

      await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

      expect(
        await screen.findByText(
          "Requested permission of org:ci exceeds requester's permission. Please contact an administrator to make the requested change."
        )
      ).toBeInTheDocument();
      expect(
        screen.getByText(
          "Requested permission of member:write exceeds requester's permission. Please contact an administrator to make the requested change."
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('combobox', {name: 'Member'})).toBeInvalid();
      expect(
        screen.getByRole('checkbox', {name: 'Continuous Integration (CI)'})
      ).toBeInvalid();
      expect(screen.getByRole('combobox', {name: 'Project'})).toBeValid();
    });

    it('handles client secret rotation', async () => {
      sentryApp = SentryAppFixture();
      sentryApp.clientSecret = undefined;

      MockApiClient.addMockResponse({
        url: `/sentry-apps/${sentryApp.slug}/`,
        body: sentryApp,
      });
      const rotateSecretApiCall = MockApiClient.addMockResponse({
        method: 'POST',
        url: `/sentry-apps/${sentryApp.slug}/rotate-secret/`,
        body: {clientSecret: 'newSecret!'},
      });

      renderComponent();
      renderGlobalModal();

      await screen.findByRole('button', {name: 'Save Changes'});
      expect(screen.getByText('hidden')).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Rotate client secret'})
      ).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Rotate client secret'}));
      // Confirm modal
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      expect(
        await screen.findByText(
          'This will be the only time your client secret is visible!'
        )
      ).toBeInTheDocument();
      expect(screen.getByText('Your new Client Secret')).toBeInTheDocument();
      expect(screen.getByLabelText<HTMLInputElement>('new-client-secret')).toHaveValue(
        'newSecret!'
      );

      expect(rotateSecretApiCall).toHaveBeenCalledTimes(1);
    });
  });
});
