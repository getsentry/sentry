import type {PropsWithChildren} from 'react';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ModalTitle} from '@sentry/scraps/modal';

import {EmailVerificationModal} from './emailVerificationModal';

describe('Email Verification Modal', () => {
  it('renders', () => {
    MockApiClient.addMockResponse({url: '/users/me/emails/', body: []});

    render(
      <EmailVerificationModal
        Body={((p: PropsWithChildren) => p.children) as any}
        Header={((p: PropsWithChildren) => p.children) as any}
        Title={ModalTitle}
      />
    );
    const message = screen.getByText(
      'Please verify your primary email address before taking this action',
      {exact: false}
    );
    expect(message.parentElement).toHaveTextContent(
      'Please verify your primary email address before taking this action, or go to your email settings.'
    );
    expect(screen.getByTestId('email-settings-link')).toHaveAttribute(
      'href',
      '/settings/account/emails/'
    );
    expect(screen.getByText('Email Addresses')).toBeInTheDocument();
  });

  it('renders with action param', () => {
    const actionMessage = 'accepting the tenet';
    MockApiClient.addMockResponse({url: '/users/me/emails/', body: []});

    render(
      <EmailVerificationModal
        Body={((p: any) => p.children) as any}
        Header={((p: any) => p.children) as any}
        Title={ModalTitle}
        actionMessage={actionMessage}
      />
    );
    const message = screen.getByText(
      'Please verify your primary email address before accepting the tenet',
      {exact: false}
    );
    expect(message.parentElement).toHaveTextContent(
      `Please verify your primary email address before ${actionMessage}, or go to your email settings.`
    );
  });
});
