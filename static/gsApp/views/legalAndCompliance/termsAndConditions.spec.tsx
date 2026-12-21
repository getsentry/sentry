import {OrganizationFixture} from 'sentry-fixture/organization';

import {PoliciesFixture} from 'getsentry-test/fixtures/policies';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {initializeOrg} from 'sentry-test/initializeOrg';
import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {TermsAndConditions} from 'getsentry/views/legalAndCompliance/termsAndConditions';

describe('TermsAndConditions', () => {
  const {organization, routerProps} = initializeOrg({});
  const subscription = SubscriptionFixture({organization});
  const policies = PoliciesFixture();

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/customers/${subscription.slug}/policies/`,
      method: 'GET',
      body: policies,
    });
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'GET',
    });
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      method: 'GET',
      body: subscription,
    });
  });

  it('renders redesign changes', async () => {
    render(<TermsAndConditions {...routerProps} subscription={subscription} />, {
      organization,
    });
    expect(await screen.findByText('Terms of Service')).toBeInTheDocument();

    // Expect no text at top of 'Terms & Conditions' section
    expect(
      screen.queryByText(/A copy of our standard terms and privacy policies/i)
    ).not.toBeInTheDocument();

    // Expect pentest to be under 'Compliance & Security' rather than 'Terms & Conditions'
    expect(
      within(screen.getByTestId('terms-and-conditions')).queryByText(
        /Penetration Test Summary/i
      )
    ).not.toBeInTheDocument();
    expect(
      within(screen.getByTestId('compliance-and-security')).getByText(
        /Penetration Test Summary/i
      )
    ).toBeInTheDocument();
  });

  describe('accepting a policy', () => {
    const billingOrg = OrganizationFixture({access: ['org:billing']});
    const policiesUrl = `/customers/${subscription.slug}/policies/`;
    const {dpa, nda, 'soc-2-bridge-letter': bridgeLetter} = policies;
    const consent = policies.terms!.consent;
    const signedDpa = {...dpa!, consent};

    it('blocks another acceptance until the pending one is saved', async () => {
      const response = Promise.withResolvers<void>();
      MockApiClient.addMockResponse({url: policiesUrl, body: {dpa}});
      const acceptRequest = MockApiClient.addMockResponse({
        url: policiesUrl,
        method: 'POST',
        body: signedDpa,
        asyncDelay: response.promise,
      });

      render(<TermsAndConditions subscription={subscription} />, {
        organization: billingOrg,
      });
      renderGlobalModal();

      await userEvent.click(
        await screen.findByRole('button', {name: 'Review and Accept'})
      );
      await userEvent.dblClick(await screen.findByRole('button', {name: 'I Accept'}));
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

      const reviewButton = screen.getByRole('button', {name: 'Review and Accept'});
      expect(reviewButton).toHaveAttribute('aria-busy', 'true');
      await userEvent.click(reviewButton);
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

      response.resolve();

      expect(await screen.findByText(/Version 1.0.0 signed/)).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Review and Accept'})
      ).not.toBeInTheDocument();
      expect(acceptRequest).toHaveBeenCalledTimes(1);
      expect(acceptRequest).toHaveBeenCalledWith(
        policiesUrl,
        expect.objectContaining({data: {policy: 'dpa', version: '1.0.0'}})
      );
    });

    it('blocks every policy that is waiting on the same parent policy', async () => {
      const response = Promise.withResolvers<void>();
      MockApiClient.addMockResponse({
        url: policiesUrl,
        body: {
          dpa,
          nda,
          soc2: {...bridgeLetter!, slug: 'soc2', name: 'SOC2 Report'},
          'soc-2-bridge-letter': bridgeLetter,
        },
      });
      MockApiClient.addMockResponse({
        url: policiesUrl,
        method: 'POST',
        body: {...nda!, consent},
        asyncDelay: response.promise,
      });

      render(<TermsAndConditions subscription={subscription} />, {
        organization: billingOrg,
      });
      renderGlobalModal();

      const compliance = within(await screen.findByTestId('compliance-and-security'));
      await userEvent.click(
        compliance.getAllByRole('button', {name: 'Review and Accept'})[0]!
      );
      await userEvent.click(await screen.findByRole('button', {name: 'I Accept'}));

      const [soc2Button, bridgeLetterButton] = compliance.getAllByRole('button', {
        name: 'Review and Accept',
      });
      expect(soc2Button).toHaveAttribute('aria-busy', 'true');
      expect(bridgeLetterButton).toHaveAttribute('aria-busy', 'true');
      // An unrelated policy can still be accepted
      expect(
        within(screen.getByTestId('terms-and-conditions')).getByRole('button', {
          name: 'Review and Accept',
        })
      ).not.toHaveAttribute('aria-busy', 'true');

      response.resolve();

      await waitFor(() => expect(soc2Button).not.toHaveAttribute('aria-busy', 'true'));
      await userEvent.click(bridgeLetterButton!);
      expect(
        await screen.findByRole('dialog', {name: 'SOC2 Bridge Letter'})
      ).toBeInTheDocument();
    });

    it('shows the existing consent when the policy was already accepted', async () => {
      MockApiClient.addMockResponse({url: policiesUrl, body: {dpa}});
      MockApiClient.addMockResponse({url: policiesUrl, method: 'POST', statusCode: 409});

      render(<TermsAndConditions subscription={subscription} />, {
        organization: billingOrg,
      });
      renderGlobalModal();

      await userEvent.click(
        await screen.findByRole('button', {name: 'Review and Accept'})
      );
      MockApiClient.addMockResponse({url: policiesUrl, body: {dpa: signedDpa}});
      await userEvent.click(await screen.findByRole('button', {name: 'I Accept'}));

      expect(await screen.findByText(/Version 1.0.0 signed/)).toBeInTheDocument();
      expect(
        screen.queryByText('Unable to accept policy. Please try again.')
      ).not.toBeInTheDocument();
    });

    it('lets the user retry after a failed acceptance', async () => {
      MockApiClient.addMockResponse({url: policiesUrl, body: {dpa}});
      MockApiClient.addMockResponse({url: policiesUrl, method: 'POST', statusCode: 500});

      render(<TermsAndConditions subscription={subscription} />, {
        organization: billingOrg,
      });
      renderGlobalModal();

      await userEvent.click(
        await screen.findByRole('button', {name: 'Review and Accept'})
      );
      await userEvent.click(await screen.findByRole('button', {name: 'I Accept'}));

      // render() and renderGlobalModal() each mount a toast host
      expect(
        await screen.findAllByText('Unable to accept policy. Please try again.')
      ).not.toHaveLength(0);
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

      MockApiClient.addMockResponse({url: policiesUrl, method: 'POST', body: signedDpa});
      await userEvent.click(screen.getByRole('button', {name: 'Review and Accept'}));
      await userEvent.click(await screen.findByRole('button', {name: 'I Accept'}));

      expect(await screen.findByText(/Version 1.0.0 signed/)).toBeInTheDocument();
    });
  });
});
