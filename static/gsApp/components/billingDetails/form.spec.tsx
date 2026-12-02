import {OrganizationFixture} from 'sentry-fixture/organization';

import {BillingDetailsFixture} from 'getsentry-test/fixtures/billingDetails';
import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {BillingDetailsForm} from './form';

describe('BillingDetailsForm', () => {
  const organization = OrganizationFixture({access: ['org:billing']});
  const billingDetails = BillingDetailsFixture();
  const defaultProps = {
    organization,
    onSubmitSuccess: jest.fn(),
    initialData: billingDetails,
  };

  beforeEach(() => {
    jest.clearAllMocks();
    jest.restoreAllMocks();
    MockApiClient.clearMockResponses();
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it('returns null for users without org:billing access', () => {
    const orgWithoutAccess = OrganizationFixture({access: []});
    const {container} = render(
      <BillingDetailsForm {...defaultProps} organization={orgWithoutAccess} />
    );

    expect(container).toBeEmptyDOMElement();
  });

  it('hides loading indicator when Stripe loads', async () => {
    render(<BillingDetailsForm {...defaultProps} />);

    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByTestId('loading-indicator')).not.toBeInTheDocument();
    });
  });

  it('shows billing email field', async () => {
    render(<BillingDetailsForm {...defaultProps} />);

    await screen.findByRole('textbox', {name: 'Billing email'});
  });

  it('shows warning when Stripe hooks return null', async () => {
    jest.useFakeTimers();

    const stripeImport = await import('@stripe/react-stripe-js');
    jest.spyOn(stripeImport, 'useStripe').mockReturnValue(null);
    jest.spyOn(stripeImport, 'useElements').mockReturnValue(null);

    render(<BillingDetailsForm {...defaultProps} />);

    await act(async () => {
      await jest.advanceTimersByTimeAsync(10000);
    });

    expect(
      screen.getByText(
        /To add or update your business address, you may need to disable any ad or tracker blocking extensions/
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Save Changes'})).toBeEnabled();

    jest.restoreAllMocks();
  });

  it('keeps submit enabled while Stripe loads', async () => {
    render(<BillingDetailsForm {...defaultProps} />);

    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Save Changes'})).toBeEnabled();
    await screen.findByRole('textbox', {name: 'Billing email'});
  });

  it('shows tax number field when country has sales tax', async () => {
    const detailsWithTax = BillingDetailsFixture({
      countryCode: 'GB',
      taxNumber: '123456789',
    });

    render(<BillingDetailsForm {...defaultProps} initialData={detailsWithTax} />);

    await screen.findByRole('textbox', {name: /VAT Number/i});
  });

  it('renders and handles cancel when provided', async () => {
    const onCancel = jest.fn();
    render(<BillingDetailsForm {...defaultProps} onCancel={onCancel} />);

    const cancelButton = screen.getByRole('button', {name: 'Cancel'});
    expect(screen.getByRole('button', {name: 'Save Changes'})).toBeInTheDocument();

    await userEvent.click(cancelButton);
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it('clears a stale region on save for countries without region choices', async () => {
    const detailsWithStaleRegion = BillingDetailsFixture({
      countryCode: 'HU',
      region: 'CA',
    });
    const updateMock = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'PUT',
      body: detailsWithStaleRegion,
    });

    render(<BillingDetailsForm {...defaultProps} initialData={detailsWithStaleRegion} />);

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => expect(updateMock).toHaveBeenCalled());
    expect(updateMock).toHaveBeenCalledWith(
      `/customers/${organization.slug}/billing-details/`,
      expect.objectContaining({data: expect.objectContaining({region: null})})
    );
  });

  it('saves the billing details and reports success', async () => {
    const onSubmitSuccess = jest.fn();
    const updateMock = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'PUT',
      body: billingDetails,
    });

    render(<BillingDetailsForm {...defaultProps} onSubmitSuccess={onSubmitSuccess} />);

    const emailInput = await screen.findByRole('textbox', {name: 'Billing email'});
    await userEvent.clear(emailInput);
    await userEvent.type(emailInput, 'billing@example.com');
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => expect(onSubmitSuccess).toHaveBeenCalledWith(billingDetails));
    expect(updateMock).toHaveBeenCalledWith(
      `/customers/${organization.slug}/billing-details/`,
      expect.objectContaining({
        method: 'PUT',
        data: {
          billingEmail: 'billing@example.com',
          companyName: 'Test company',
          addressLine1: '123 Street',
          addressLine2: '',
          city: 'San Francisco',
          region: 'CA',
          postalCode: '12345',
          countryCode: 'US',
          taxNumber: null,
        },
      })
    );
  });

  it('asks for a valid billing email before saving', async () => {
    const updateMock = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'PUT',
      body: billingDetails,
    });

    render(<BillingDetailsForm {...defaultProps} />);

    const emailInput = await screen.findByRole('textbox', {name: 'Billing email'});
    await userEvent.clear(emailInput);
    await userEvent.type(emailInput, 'not an email');
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    expect(await screen.findByText('Enter a valid email address')).toBeInTheDocument();
    expect(updateMock).not.toHaveBeenCalled();
  });

  it('asks for an address before saving', async () => {
    const updateMock = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'PUT',
      body: billingDetails,
    });

    render(
      <BillingDetailsForm
        {...defaultProps}
        initialData={BillingDetailsFixture({addressLine1: null})}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    expect(await screen.findByText('Enter your business address')).toBeInTheDocument();
    expect(updateMock).not.toHaveBeenCalled();
  });

  it('shows field errors from the server and reports the error to the parent', async () => {
    const onSubmitError = jest.fn();
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'PUT',
      body: {billingEmail: ['This email is not allowed']},
      statusCode: 400,
    });

    render(<BillingDetailsForm {...defaultProps} onSubmitError={onSubmitError} />);

    await screen.findByRole('textbox', {name: 'Billing email'});
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    expect(await screen.findByText('This email is not allowed')).toBeInTheDocument();
    expect(onSubmitError).toHaveBeenCalledTimes(1);
    expect(defaultProps.onSubmitSuccess).not.toHaveBeenCalled();
  });

  it('shows request errors without a field in a toast', async () => {
    const errorToast = jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'PUT',
      body: {detail: 'Billing details are locked'},
      statusCode: 400,
    });

    render(<BillingDetailsForm {...defaultProps} />);

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() =>
      expect(errorToast).toHaveBeenCalledWith('Billing details are locked')
    );
    expect(defaultProps.onSubmitSuccess).not.toHaveBeenCalled();
  });
});
