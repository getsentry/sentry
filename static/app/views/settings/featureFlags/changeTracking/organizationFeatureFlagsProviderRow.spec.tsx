import {RouteComponentPropsFixture} from 'sentry-fixture/routeComponentPropsFixture';
import {SecretFixture} from 'sentry-fixture/secret';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {Table} from '@sentry/scraps/table';

import {OrganizationsStore} from 'sentry/stores/organizationsStore';

import {OrganizationFeatureFlagsProviderRow} from './organizationFeatureFlagsProviderRow';

describe('OrganizationFeatureFlagsProviderRow', () => {
  const {organization} = initializeOrg();

  const removeSecret = jest.fn();

  const secret = SecretFixture();

  const defaultProps = {
    organization,
    isRemoving: false,
    secret,
    removeSecret,
    ...RouteComponentPropsFixture({params: {orgId: organization.slug}}),
    route: {},
  };

  beforeEach(() => {
    MockApiClient.addMockResponse({url: '/organizations/org-slug/users/1234/', body: {}});
    OrganizationsStore.addOrReplace(organization);
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('shows secret and provider name', () => {
    render(
      <Table>
        <OrganizationFeatureFlagsProviderRow {...defaultProps} />
      </Table>
    );

    expect(screen.getByLabelText('Secret preview')).toHaveTextContent('123abc*****');
    expect(screen.getByText('launchdarkly')).toBeInTheDocument();
  });

  describe('removing', () => {
    it('does not allow to remove without access', () => {
      const props = {...defaultProps, removeSecret: undefined};

      render(
        <Table>
          <OrganizationFeatureFlagsProviderRow {...props} />
        </Table>
      );

      expect(
        screen.getByRole('button', {name: 'Remove secret for launchdarkly provider'})
      ).toBeDisabled();
    });

    it('allows to remove', async () => {
      render(
        <Table>
          <OrganizationFeatureFlagsProviderRow {...defaultProps} />
        </Table>
      );
      renderGlobalModal();

      expect(
        screen.getByRole('button', {name: 'Remove secret for launchdarkly provider'})
      ).toBeEnabled();

      await userEvent.click(
        screen.getByRole('button', {name: 'Remove secret for launchdarkly provider'})
      );
      // Confirm modal
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      expect(removeSecret).toHaveBeenCalledWith(1); // the id of the secret
    });

    it('does not allow to remove while removing in progress', () => {
      const props = {...defaultProps, isRemoving: true};

      render(
        <Table>
          <OrganizationFeatureFlagsProviderRow {...props} />
        </Table>
      );

      expect(
        screen.getByRole('button', {name: 'Remove secret for launchdarkly provider'})
      ).toBeDisabled();
    });
  });
});
