import React from 'react';
import {Elements} from '@stripe/react-stripe-js';
import {useStore} from 'zustand';

import {useResolvedTheme} from '@sentry/scraps/theme';

import {ConfigStore} from 'sentry/stores/configStore';

import {useStripeInstance, useStripePublishKey} from 'getsentry/hooks/useStripeInstance';

export function StripeWrapper({
  paymentElementMode,
  amount,
  children,
}: {
  children: React.ReactNode;
  amount?: number;
  paymentElementMode?: 'setup' | 'payment';
}) {
  const stripe = useStripeInstance();
  const publishKey = useStripePublishKey();
  const theme = useResolvedTheme();
  const prefersDarkMode = useStore(ConfigStore, state => state.theme) === 'dark';

  // NOTE: These need to match what we set in the backend
  // for payment and setup intents
  const modeBasedOptions = paymentElementMode
    ? {
        mode: paymentElementMode,
        setupFutureUsage: 'off_session' as const,
        captureMethod: 'automatic' as const,
        paymentMethodTypes: ['card'],
        amount,
      }
    : {};

  return (
    <Elements
      // Elements can't switch Stripe instances, so a new account remounts it.
      key={publishKey}
      stripe={stripe}
      options={{
        currency: 'usd',
        loader: 'always',
        appearance: {
          theme: prefersDarkMode ? 'night' : 'stripe',
          variables: {
            colorBackground: theme.tokens.background.primary,
            borderRadius: theme.radius.md,
            colorText: theme.tokens.content.primary,
            colorDanger: theme.tokens.content.danger,
            colorSuccess: theme.tokens.content.success,
            colorWarning: theme.tokens.content.warning,
            iconColor: theme.tokens.content.primary,
          },
          rules: {
            '.Input': {
              fontSize: theme.font.size.md,
              boxShadow: `0px 2px 0px 0px ${theme.tokens.interactive.chonky.debossed.neutral.chonk} inset`,
              backgroundColor:
                theme.tokens.interactive.chonky.debossed.neutral.background,
              padding: `${theme.space.lg} ${theme.space.xl}`,
            },
            '.Label': {
              fontSize: theme.font.size.sm,
              color: theme.tokens.content.secondary,
            },
          },
        },
        ...modeBasedOptions,
      }}
    >
      {children}
    </Elements>
  );
}
