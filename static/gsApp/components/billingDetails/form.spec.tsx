import {useEffect} from 'react';
import type {StripeAddressElementChangeEvent, StripeElements} from '@stripe/stripe-js';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {BillingDetailsFixture} from 'getsentry-test/fixtures/billingDetails';
import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {BillingDetailsForm} from './form';

type StripeAddress = StripeAddressElementChangeEvent['value']['address'];

/** Captures the Stripe element's props so tests can change the address. */
async function mockAddressElement() {
  const {AddressElement} = await import('@stripe/react-stripe-js');
  const addressElement = jest.mocked(AddressElement);
  addressElement.mockClear();

  return (address: Partial<StripeAddress>) => {
    act(() =>
      addressElement.mock.lastCall?.[0].onChange?.({
        elementType: 'address',
        elementMode: 'billing',
        empty: false,
        complete: true,
        isNewAddress: true,
        value: {
          name: 'New company',
          address: {
            line1: '123 Street',
            line2: null,
            city: 'San Francisco',
            state: 'CA',
            postal_code: '12345',
            country: 'US',
            ...address,
          },
        },
      })
    );
  };
}

/** Stubs the check that makes Stripe mark its own incomplete inputs. */
async function mockAddressValidation({complete}: {complete: boolean}) {
  const getValue = jest.fn().mockResolvedValue({complete});
  const {useElements} = await import('@stripe/react-stripe-js');
  jest
    .mocked(useElements)
    .mockReturnValue({getElement: () => ({getValue})} as unknown as StripeElements);
  return getValue;
}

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

    render(<BillingDetailsForm {...defaultProps} onCancel={jest.fn()} />);

    await act(async () => {
      await jest.advanceTimersByTimeAsync(10000);
    });

    expect(
      screen.getByText(
        /To add or update your business address, you may need to disable any ad or tracker blocking extensions/
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Cancel'})).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Save Changes'})).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();

    jest.restoreAllMocks();
  });

  it('shows the fields and buttons once Stripe loads', async () => {
    render(<BillingDetailsForm {...defaultProps} onCancel={jest.fn()} />);

    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();

    expect(
      await screen.findByRole('textbox', {name: 'Billing email'})
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Cancel'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Save Changes'})).toBeEnabled();
    expect(screen.queryByTestId('loading-indicator')).not.toBeInTheDocument();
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

    const cancelButton = await screen.findByRole('button', {name: 'Cancel'});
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

    await userEvent.click(await screen.findByRole('button', {name: 'Save Changes'}));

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
    await userEvent.click(await screen.findByRole('button', {name: 'Save Changes'}));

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
    await userEvent.click(await screen.findByRole('button', {name: 'Save Changes'}));

    expect(await screen.findByText('Enter a valid email address')).toBeInTheDocument();
    expect(updateMock).not.toHaveBeenCalled();
  });

  it('shows field errors from the server on the field', async () => {
    const errorToast = jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'PUT',
      body: {billingEmail: ['This email is not allowed']},
      statusCode: 400,
    });

    render(<BillingDetailsForm {...defaultProps} />);

    await userEvent.click(await screen.findByRole('button', {name: 'Save Changes'}));

    expect(await screen.findByText('This email is not allowed')).toBeInTheDocument();
    expect(errorToast).not.toHaveBeenCalled();
    expect(defaultProps.onSubmitSuccess).not.toHaveBeenCalled();
  });

  it('asks Stripe to mark incomplete inputs when the address is rejected', async () => {
    const errorToast = jest.spyOn(toast, 'error');
    const getValue = await mockAddressValidation({complete: false});
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'PUT',
      body: {city: ['A valid city is required.']},
      statusCode: 400,
    });

    render(<BillingDetailsForm {...defaultProps} />);
    await userEvent.click(await screen.findByRole('button', {name: 'Save Changes'}));

    await waitFor(() => expect(getValue).toHaveBeenCalledTimes(1));
    expect(errorToast).not.toHaveBeenCalled();
    expect(defaultProps.onSubmitSuccess).not.toHaveBeenCalled();
  });

  it('shows address errors in a toast when Stripe finds the address complete', async () => {
    const errorToast = jest.spyOn(toast, 'error');
    await mockAddressValidation({complete: true});
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'PUT',
      body: {
        city: ['Ensure this field has no more than 100 characters.'],
        region: ['A valid region is required.'],
      },
      statusCode: 400,
    });

    render(<BillingDetailsForm {...defaultProps} />);
    await userEvent.click(await screen.findByRole('button', {name: 'Save Changes'}));

    await waitFor(() =>
      expect(errorToast).toHaveBeenCalledWith(
        'Ensure this field has no more than 100 characters. A valid region is required.'
      )
    );
  });

  it('saves after a tax number error is fixed by changing the country', async () => {
    const changeAddress = await mockAddressElement();
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'PUT',
      body: {taxNumber: ['The VAT number could not be validated.']},
      statusCode: 400,
    });

    render(
      <BillingDetailsForm
        {...defaultProps}
        initialData={BillingDetailsFixture({countryCode: 'IT', taxNumber: '123'})}
      />
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Save Changes'}));
    expect(
      await screen.findByText('The VAT number could not be validated.')
    ).toBeInTheDocument();

    const updateMock = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'PUT',
      body: billingDetails,
    });
    changeAddress({country: 'US', state: 'CA'});
    await userEvent.click(await screen.findByRole('button', {name: 'Save Changes'}));

    await waitFor(() => expect(defaultProps.onSubmitSuccess).toHaveBeenCalled());
    expect(updateMock).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({data: expect.objectContaining({taxNumber: null})})
    );
  });

  it('saves the address entered in the Stripe element', async () => {
    const changeAddress = await mockAddressElement();
    const updateMock = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'PUT',
      body: billingDetails,
    });

    render(<BillingDetailsForm {...defaultProps} />);
    expect(
      screen.queryByRole('textbox', {name: 'GST/HST Number'})
    ).not.toBeInTheDocument();

    changeAddress({
      line1: '1 King Street',
      line2: 'Floor 2',
      city: 'Toronto',
      state: 'ON',
      postal_code: 'M5H 1A1',
      country: 'CA',
    });
    await userEvent.type(
      await screen.findByRole('textbox', {name: 'GST/HST Number'}),
      '12345'
    );
    await userEvent.click(await screen.findByRole('button', {name: 'Save Changes'}));

    await waitFor(() => expect(updateMock).toHaveBeenCalled());
    expect(updateMock).toHaveBeenCalledWith(
      `/customers/${organization.slug}/billing-details/`,
      expect.objectContaining({
        data: {
          billingEmail: billingDetails.billingEmail,
          companyName: 'New company',
          addressLine1: '1 King Street',
          addressLine2: 'Floor 2',
          city: 'Toronto',
          region: 'ON',
          postalCode: 'M5H 1A1',
          countryCode: 'CA',
          taxNumber: '12345',
        },
      })
    );
  });

  it('shows only the warning and cancel when the Stripe element fails to load', async () => {
    const stripeImport = await import('@stripe/react-stripe-js');
    jest.mocked(stripeImport.AddressElement).mockImplementationOnce(({onLoadError}) => {
      useEffect(() => {
        onLoadError?.({elementType: 'address', error: {type: 'api_connection_error'}});
      }, [onLoadError]);
      return null;
    });

    render(<BillingDetailsForm {...defaultProps} onCancel={jest.fn()} />);

    expect(await screen.findByText(/tracker blocking extensions/)).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Cancel'})).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Save Changes'})).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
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

    await userEvent.click(await screen.findByRole('button', {name: 'Save Changes'}));

    await waitFor(() =>
      expect(errorToast).toHaveBeenCalledWith('Billing details are locked')
    );
    expect(defaultProps.onSubmitSuccess).not.toHaveBeenCalled();
  });
});
