import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {makeClosableHeader, ModalBody, ModalFooter} from '@sentry/scraps/modal';

import {registerOverride} from 'sentry/overrideRegistry';
import {ConfigStore} from 'sentry/stores/configStore';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import type {SuperuserAccessCategoryProps} from 'sentry/types/overrides';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {App} from 'sentry/views/app';

import {SudoModal} from './sudoModal';

function TestAccessCategory({RadioItem}: SuperuserAccessCategoryProps) {
  return <RadioItem value="development">Development</RadioItem>;
}

describe('Sudo Modal', () => {
  const setHasPasswordAuth = (hasPasswordAuth: boolean) =>
    ConfigStore.set('user', {...ConfigStore.get('user'), hasPasswordAuth});

  beforeEach(() => {
    window.__initialData = {
      ...window.__initialData,
      links: {
        organizationUrl: 'https://albertos-apples.sentry.io',
        regionUrl: 'https://albertos-apples.sentry.io',
        sentryUrl: 'https://sentry.io',
      },
    };

    const organization = OrganizationFixture();

    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({url: '/assistant/', body: []});
    MockApiClient.addMockResponse({url: '/organizations/', body: [organization]});
    MockApiClient.addMockResponse({url: '/organizations/org-slug/', body: organization});
    MockApiClient.addMockResponse({url: '/organizations/org-slug/teams/', body: []});
    MockApiClient.addMockResponse({url: '/organizations/org-slug/projects/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/',
      method: 'DELETE',
      statusCode: 401,
      body: {detail: {code: 'sudo-required', username: 'test@test.com'}},
    });
    MockApiClient.addMockResponse({url: '/authenticators/', body: []});
    OrganizationStore.reset();
  });

  it('can delete an org with sudo flow', async () => {
    setHasPasswordAuth(true);

    const successCb = jest.fn();
    const errorCb = jest.fn();

    // Should return w/ `sudoRequired`
    new MockApiClient().request('/organizations/org-slug/', {
      method: 'DELETE',
      success: successCb,
      error: errorCb,
    });

    render(<App />);

    // Should have Modal + input
    expect(await screen.findByRole('dialog')).toBeInTheDocument();

    // Original callbacks should not have been called
    expect(successCb).not.toHaveBeenCalled();
    expect(errorCb).not.toHaveBeenCalled();

    // Clear mocks and allow DELETE
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({url: '/authenticators/', body: []});
    const orgDeleteMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/',
      method: 'DELETE',
      statusCode: 200,
    });
    const sudoMock = MockApiClient.addMockResponse({
      url: '/auth/',
      method: 'PUT',
      statusCode: 200,
    });

    expect(sudoMock).not.toHaveBeenCalled();

    // "Sudo" auth
    await userEvent.type(await screen.findByLabelText('Password'), 'password');
    await userEvent.click(screen.getByRole('button', {name: 'Confirm Password'}));

    expect(sudoMock).toHaveBeenCalledWith(
      '/auth/',
      expect.objectContaining({
        method: 'PUT',
        data: {isSuperuserModal: false, password: 'password'},
      })
    );

    // Retry API request
    await waitFor(() => expect(successCb).toHaveBeenCalled());
    expect(orgDeleteMock).toHaveBeenCalledWith(
      '/organizations/org-slug/',
      expect.objectContaining({method: 'DELETE'})
    );

    // Sudo Modal should be closed
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('shows button to redirect if user does not have password auth', async () => {
    setHasPasswordAuth(false);

    // Should return w/ `sudoRequired` and trigger the modal to open
    new MockApiClient().request('/organizations/org-slug/', {method: 'DELETE'});

    render(<App />);

    // Should have Modal + input
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(await screen.findByRole('button', {name: 'Continue'})).toHaveAttribute(
      'href',
      '/auth/login/?next=http%3A%2F%2Flocalhost%2F'
    );
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument();
  });

  it('authenticates staff through the staff endpoint and reloads bootstrap', async () => {
    ConfigStore.set('disableU2FForSUForm', true);
    const authenticate = MockApiClient.addMockResponse({
      url: '/staff-auth/',
      method: 'PUT',
    });
    render(
      <SudoModal
        Header={makeClosableHeader(jest.fn())}
        Body={ModalBody}
        Footer={ModalFooter}
        closeModal={jest.fn()}
        accessMode="staff"
      />
    );

    await waitFor(() =>
      expect(authenticate).toHaveBeenCalledWith(
        '/staff-auth/',
        expect.objectContaining({method: 'PUT', data: {}})
      )
    );
    expect(testableWindowLocation.reload).toHaveBeenCalled();
  });

  it('retries a write interrupted by staff auth instead of reloading', async () => {
    ConfigStore.set('disableU2FForSUForm', true);
    MockApiClient.addMockResponse({
      url: '/_admin/test-orgs/',
      method: 'POST',
      statusCode: 403,
      body: {detail: {code: 'staff-required'}},
    });
    // Holds staff auth until the write's mock is swapped for a successful one.
    const {promise: staffAuthDelay, resolve: finishStaffAuth} =
      Promise.withResolvers<void>();
    MockApiClient.addMockResponse({
      url: '/staff-auth/',
      method: 'PUT',
      asyncDelay: staffAuthDelay,
    });
    const successCb = jest.fn();

    new MockApiClient().request('/_admin/test-orgs/', {
      method: 'POST',
      success: successCb,
    });

    render(<App />);
    expect(await screen.findByRole('dialog')).toBeInTheDocument();

    const createRequest = MockApiClient.addMockResponse({
      url: '/_admin/test-orgs/',
      method: 'POST',
      body: {slug: 'test-org'},
    });
    act(() => finishStaffAuth());

    await waitFor(() =>
      expect(successCb).toHaveBeenCalledWith(
        {slug: 'test-org'},
        expect.anything(),
        expect.anything()
      )
    );
    expect(createRequest).toHaveBeenCalledTimes(1);
    expect(testableWindowLocation.reload).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('reloads instead of retrying a read interrupted by staff auth', async () => {
    ConfigStore.set('disableU2FForSUForm', true);
    MockApiClient.addMockResponse({
      url: '/_admin/test-orgs/',
      statusCode: 403,
      body: {detail: {code: 'staff-required'}},
    });

    MockApiClient.addMockResponse({url: '/staff-auth/', method: 'PUT'});

    new MockApiClient().request('/_admin/test-orgs/');

    render(<App />);

    await waitFor(() => expect(testableWindowLocation.reload).toHaveBeenCalled());
  });

  it('waits for bootstrap requests before authenticating staff', async () => {
    ConfigStore.set('disableU2FForSUForm', true);
    const {promise, resolve} = Promise.withResolvers<void>();
    const organization = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/',
      body: OrganizationFixture(),
      asyncDelay: promise,
    });
    const authenticate = MockApiClient.addMockResponse({
      url: '/staff-auth/',
      method: 'PUT',
    });
    render(
      <SudoModal
        Header={makeClosableHeader(jest.fn())}
        Body={ModalBody}
        Footer={ModalFooter}
        closeModal={jest.fn()}
        accessMode="staff"
      />,
      {
        initialRouterConfig: {
          route: '/organizations/:orgId/',
          location: {pathname: '/organizations/org-slug/'},
        },
      }
    );

    await waitFor(() => expect(organization).toHaveBeenCalled());
    expect(authenticate).not.toHaveBeenCalled();
    act(() => resolve());
    await waitFor(() => expect(authenticate).toHaveBeenCalledTimes(1));
  });

  it('requires a security key for staff authentication', async () => {
    ConfigStore.set('disableU2FForSUForm', false);
    render(
      <SudoModal
        Header={makeClosableHeader(jest.fn())}
        Body={ModalBody}
        Footer={ModalFooter}
        closeModal={jest.fn()}
        accessMode="staff"
      />
    );

    expect(
      await screen.findByText('Please add a U2F authenticator to your Sentry account')
    ).toBeInTheDocument();
  });

  describe('superuser', () => {
    beforeEach(() => {
      registerOverride('component:superuser-access-category', TestAccessCategory);
      ConfigStore.set('isSelfHosted', false);
      ConfigStore.set('validateSUForm', true);
      ConfigStore.set('disableU2FForSUForm', false);
      setHasPasswordAuth(true);
    });

    function renderSuperuserModal() {
      return render(
        <SudoModal
          Header={makeClosableHeader(jest.fn())}
          Body={ModalBody}
          Footer={ModalFooter}
          closeModal={jest.fn()}
          accessMode="superuser"
        />
      );
    }

    it('retries a write interrupted by org authorization instead of reloading', async () => {
      const authRequest = MockApiClient.addMockResponse({url: '/auth/', method: 'PUT'});
      const retryRequest = jest.fn().mockResolvedValue(undefined);
      const closeModal = jest.fn();

      render(
        <SudoModal
          Header={makeClosableHeader(jest.fn())}
          Body={ModalBody}
          Footer={ModalFooter}
          closeModal={closeModal}
          accessMode="superuser"
          orgSlug="org-slug"
          retryRequest={retryRequest}
        />
      );

      await userEvent.click(await screen.findByRole('radio', {name: 'Development'}));
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Reason for Access'}),
        'Investigating an issue'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

      await waitFor(() => expect(closeModal).toHaveBeenCalled());
      expect(authRequest).toHaveBeenCalledWith(
        '/auth/',
        expect.objectContaining({
          data: expect.objectContaining({isSuperuserOrgAuth: true, orgSlug: 'org-slug'}),
        })
      );
      expect(retryRequest).toHaveBeenCalledTimes(1);
      expect(testableWindowLocation.reload).not.toHaveBeenCalled();
    });

    it('captures access details before starting WebAuthn', async () => {
      MockApiClient.addMockResponse({
        url: '/authenticators/',
        body: [{id: 'u2f', challenge: {}}],
      });
      const authRequest = MockApiClient.addMockResponse({url: '/auth/', method: 'PUT'});

      renderSuperuserModal();

      await userEvent.click(await screen.findByRole('radio', {name: 'Development'}));
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Reason for Access'}),
        'Investigating an issue'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

      // Access form is replaced by the "Change reason" step; no auth call yet.
      expect(
        await screen.findByRole('button', {name: 'Change reason'})
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Re-authenticate'})).toBeInTheDocument();
      expect(
        screen.queryByRole('textbox', {name: 'Reason for Access'})
      ).not.toBeInTheDocument();
      expect(authRequest).not.toHaveBeenCalled();
    });

    it('validates the access category and reason before continuing', async () => {
      MockApiClient.addMockResponse({
        url: '/authenticators/',
        body: [{id: 'u2f', challenge: {}}],
      });

      renderSuperuserModal();

      await userEvent.click(await screen.findByRole('button', {name: 'Continue'}));

      expect(await screen.findByText('Select an access category')).toBeInTheDocument();
      expect(
        screen.getByText('Enter a reason of at least 4 characters')
      ).toBeInTheDocument();
    });

    it('submits COPS/CSM access details when U2F is disabled', async () => {
      ConfigStore.set('disableU2FForSUForm', true);
      const authRequest = MockApiClient.addMockResponse({url: '/auth/', method: 'PUT'});

      renderSuperuserModal();

      await userEvent.click(await screen.findByRole('button', {name: 'COPS/CSM'}));

      await waitFor(() => {
        expect(authRequest).toHaveBeenCalledWith(
          '/auth/',
          expect.objectContaining({
            method: 'PUT',
            data: {
              isSuperuserModal: true,
              superuserAccessCategory: 'cops_csm',
              superuserReason: 'COPS and CSM use',
            },
          })
        );
      });
    });

    it('submits the typed reason when pressing Enter', async () => {
      ConfigStore.set('disableU2FForSUForm', true);
      const authRequest = MockApiClient.addMockResponse({url: '/auth/', method: 'PUT'});

      renderSuperuserModal();

      await userEvent.click(await screen.findByRole('radio', {name: 'Development'}));
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Reason for Access'}),
        'Investigating an issue{Enter}'
      );

      await waitFor(() => {
        expect(authRequest).toHaveBeenCalledWith(
          '/auth/',
          expect.objectContaining({
            data: {
              isSuperuserModal: true,
              superuserAccessCategory: 'development',
              superuserReason: 'Investigating an issue',
            },
          })
        );
      });
    });

    it('authorizes the current org when starting a superuser session', async () => {
      ConfigStore.set('disableU2FForSUForm', true);
      const authRequest = MockApiClient.addMockResponse({url: '/auth/', method: 'PUT'});

      render(
        <SudoModal
          Header={makeClosableHeader(jest.fn())}
          Body={ModalBody}
          Footer={ModalFooter}
          closeModal={jest.fn()}
          accessMode="superuser"
        />,
        {
          initialRouterConfig: {
            route: '/organizations/:orgId/',
            location: {pathname: '/organizations/org-slug/'},
          },
        }
      );

      await userEvent.click(await screen.findByRole('button', {name: 'COPS/CSM'}));

      await waitFor(() => {
        expect(authRequest).toHaveBeenCalledWith(
          '/auth/',
          expect.objectContaining({
            method: 'PUT',
            data: {
              isSuperuserModal: true,
              superuserAccessCategory: 'cops_csm',
              superuserReason: 'COPS and CSM use',
              superuserOrgSlug: 'org-slug',
            },
          })
        );
      });
    });

    it('reports a missing authenticator instead of a silently inert submit', async () => {
      ConfigStore.set('isSelfHosted', true);
      MockApiClient.addMockResponse({url: '/authenticators/', body: []});
      setHasPasswordAuth(false);

      renderSuperuserModal();

      expect(
        await screen.findByText('Please add a U2F authenticator to your Sentry account')
      ).toBeInTheDocument();
    });

    it('stays on the access step when there is no authenticator', async () => {
      MockApiClient.addMockResponse({url: '/authenticators/', body: []});

      renderSuperuserModal();

      await userEvent.click(await screen.findByRole('radio', {name: 'Development'}));
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Reason for Access'}),
        'Investigating an issue'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

      expect(
        await screen.findByText('Please add a U2F authenticator to your Sentry account')
      ).toBeInTheDocument();
      expect(
        screen.getByRole('textbox', {name: 'Reason for Access'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Re-authenticate'})
      ).not.toBeInTheDocument();
    });

    it('shows an error when authentication fails', async () => {
      ConfigStore.set('disableU2FForSUForm', true);
      MockApiClient.addMockResponse({
        url: '/auth/',
        method: 'PUT',
        statusCode: 403,
        body: {detail: {code: 'invalid_password'}},
      });

      renderSuperuserModal();

      await userEvent.click(await screen.findByRole('radio', {name: 'Development'}));
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Reason for Access'}),
        'Investigating an issue'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

      expect(await screen.findByText('Incorrect password')).toBeInTheDocument();
    });
  });
});
