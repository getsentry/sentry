import type {ComponentProps, PropsWithChildren} from 'react';
import styled from '@emotion/styled';
import {
  AllAuthenticatorsFixture,
  AuthenticatorsFixture,
} from 'sentry-fixture/authenticators';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {RecoveryOptionsModal} from './recoveryOptionsModal';

const ModalSection = styled((c: PropsWithChildren) => c.children)();

function ExampleRecoveryOptionsModal({
  closeModal,
}: Pick<ComponentProps<typeof RecoveryOptionsModal>, 'closeModal'>) {
  return (
    <RecoveryOptionsModal
      Body={ModalSection}
      Header={p => <span>{p.children}</span>}
      Footer={ModalSection}
      authenticatorName="Authenticator App"
      closeModal={closeModal}
    />
  );
}

describe('RecoveryOptionsModal', () => {
  const closeModal = jest.fn();
  const mockId = AuthenticatorsFixture().Recovery().authId;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: '/users/me/authenticators/',
      method: 'GET',
      body: AllAuthenticatorsFixture(),
    });
  });

  it('can redirect to recovery codes if user skips backup phone setup', async () => {
    render(<ExampleRecoveryOptionsModal closeModal={closeModal} />);
    const skipButton = await screen.findByRole('button', {name: 'Skip this step'});

    expect(
      screen.queryByRole('button', {name: 'Get Recovery Codes'})
    ).not.toBeInTheDocument();

    // skip backup phone setup
    await userEvent.click(skipButton);

    const getCodesbutton = screen.getByRole('button', {name: 'Get Recovery Codes'});
    expect(getCodesbutton).toBeInTheDocument();

    expect(getCodesbutton).toHaveAttribute(
      'href',
      `/settings/account/security/mfa/${mockId}/`
    );

    await userEvent.click(getCodesbutton);
    expect(closeModal).toHaveBeenCalled();
  });

  it('can redirect to backup phone setup', async () => {
    render(<ExampleRecoveryOptionsModal closeModal={closeModal} />);

    const backupPhoneButton = await screen.findByRole('button', {
      name: 'Add a Phone Number',
    });

    expect(backupPhoneButton).toBeInTheDocument();
    expect(backupPhoneButton).toHaveAttribute(
      'href',
      '/settings/account/security/mfa/sms/enroll/'
    );

    await userEvent.click(backupPhoneButton);
    expect(closeModal).toHaveBeenCalled();
  });

  it('skips backup phone setup if text message authenticator unavailable', async () => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: '/users/me/authenticators/',
      method: 'GET',
      body: [AuthenticatorsFixture().Totp(), AuthenticatorsFixture().Recovery()],
    });

    render(<ExampleRecoveryOptionsModal closeModal={closeModal} />);

    const getCodesbutton = await screen.findByRole('button', {
      name: 'Get Recovery Codes',
    });
    expect(getCodesbutton).toBeInTheDocument();

    expect(getCodesbutton).toHaveAttribute(
      'href',
      `/settings/account/security/mfa/${mockId}/`
    );

    expect(
      screen.queryByRole('button', {name: 'Skip this step'})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Add a Phone Number'})
    ).not.toBeInTheDocument();
  });

  it('renders the error message on API error', async () => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: '/users/me/authenticators/',
      method: 'GET',
      statusCode: 500,
    });

    render(<ExampleRecoveryOptionsModal closeModal={closeModal} />);

    const error = await screen.findByText('There was an error loading authenticators.');
    expect(error).toBeInTheDocument();
  });
});
