import {useEffect, useRef} from 'react';
import {useLocation} from 'react-router';
import {useMutation, useQuery} from '@tanstack/react-query';
import {parseAsString, useQueryState, useQueryStates} from 'nuqs';

import {
  isRecentSignInRequired,
  isSudoCanceled,
} from 'sentry/components/tokenOrganizations/signInErrors';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {canRetryOAuthRequest} from 'sentry/views/authV2/oauth/errors';
import {authorizationDecisionMutationOptions} from 'sentry/views/authV2/oauth/mutations';
import {
  authorizationConsentQueryOptions,
  authorizationContextQueryOptions,
} from 'sentry/views/authV2/oauth/queries';
import type {
  AuthorizationParameters,
  AuthorizationConsent,
  ChosenOrganizations,
  OAuthContext,
  OAuthDecision,
} from 'sentry/views/authV2/oauth/types';
import {useOAuthAuthenticationState} from 'sentry/views/authV2/oauth/useOAuthAuthenticationState';
import {useOAuthSession} from 'sentry/views/authV2/oauth/useOAuthSession';

const authorizationParsers = {
  client_id: parseAsString,
  response_type: parseAsString,
  redirect_uri: parseAsString,
  scope: parseAsString,
  state: parseAsString,
  code_challenge: parseAsString,
  code_challenge_method: parseAsString,
  prompt: parseAsString,
};

export function useOAuthAuthorizeFlow() {
  const location = useLocation();
  const [authorizationValues] = useQueryStates(authorizationParsers);
  const [forcePromptParam] = useQueryState('force_prompt');
  const params: AuthorizationParameters = Object.fromEntries(
    Object.entries(authorizationValues).flatMap(([key, value]) =>
      value === null ? [] : [[key, value]]
    )
  );

  // Application details must be available before login; consent transactions belong
  // to the current session and are prepared only after the request is validated.
  const session = useOAuthSession(`${location.pathname}${location.search}`);
  const contextQuery = useQuery(authorizationContextQueryOptions(params));
  const consentQuery = useQuery({
    ...authorizationConsentQueryOptions(params, session.sessionKey),
    enabled: contextQuery.data?.stage === 'context' && !session.needsAuthentication,
  });

  const decision = useMutation({
    ...authorizationDecisionMutationOptions(),
    onSuccess: result => testableWindowLocation.assign(result.redirectUrl),
  });
  const submittedTransaction = useRef<string | null>(null);

  const consent = consentQuery.data;

  const authentication = useOAuthAuthenticationState({
    session,
    consentError: consentQuery.error,
    isPreparingConsent: consentQuery.isPending,
  });

  const redirectUrl =
    contextQuery.data?.stage === 'redirect'
      ? contextQuery.data.redirectUrl
      : consent?.stage === 'redirect'
        ? consent.redirectUrl
        : undefined;

  useEffect(() => {
    if (redirectUrl) {
      testableWindowLocation.assign(redirectUrl);
    }
  }, [redirectUrl]);

  // Prior consent can skip the prompt, but approval still needs a fresh transaction.
  // Remember its submission because an effect rerun must not redeem it twice.
  const forcePrompt = Boolean(forcePromptParam);
  const autoApprove =
    consent?.stage === 'consent' && consent.hasExistingConsent && !forcePrompt;
  const {mutate} = decision;

  useEffect(() => {
    if (
      !autoApprove ||
      consent?.stage !== 'consent' ||
      submittedTransaction.current === consent.transactionId ||
      session.switchAccount.isPending
    ) {
      return;
    }

    submittedTransaction.current = consent.transactionId;
    mutate({
      transactionId: consent.transactionId,
      op: 'approve',
      organizationIds: consent.tokenOrganizations?.selectedIds ?? undefined,
    });
  }, [autoApprove, consent, mutate, session.switchAccount.isPending]);

  // prompt=login: sign out so the existing session cannot satisfy reauthentication.
  // Signing in starts a new session, which prepares consent again.
  const reauthenticate = consent?.stage === 'reauthenticate';
  const reauthenticatedSession = useRef<string | null>(null);
  const {mutate: signOut} = session.switchAccount;

  useEffect(() => {
    if (!reauthenticate || reauthenticatedSession.current === session.sessionKey) {
      return;
    }

    reauthenticatedSession.current = session.sessionKey;
    signOut();
  }, [reauthenticate, session.sessionKey, signOut]);

  // Consent belongs to the current account. Block decisions during account switching
  // so a transaction prepared for the previous account cannot be submitted.
  const actions = {
    onAuthenticated: session.onAuthenticated,
    switchAccount: () => {
      if (
        !decision.isPending &&
        !decision.isSuccess &&
        !session.switchAccount.isPending
      ) {
        session.switchAccount.mutate(undefined, {
          onSuccess: didRedirect => {
            if (!didRedirect) {
              decision.reset();
            }
          },
        });
      }
    },

    retry: () => {
      decision.reset();
      // A failed prompt=login sign-out must not resurface before the next attempt.
      session.switchAccount.reset();
      session.refresh();
      void contextQuery.refetch();
    },

    decide: (op: OAuthDecision, organizations?: ChosenOrganizations) => {
      if (
        consent?.stage === 'consent' &&
        !decision.isPending &&
        !session.switchAccount.isPending &&
        !session.hasLoggedOut &&
        !session.needsAuthentication
      ) {
        mutate({transactionId: consent.transactionId, op, ...organizations});
      }
    },
  };

  // The request is still valid when the user didn't confirm who they are.
  const needsSignIn = isRecentSignInRequired(decision.error);
  const canDecideAgain = needsSignIn || isSudoCanceled(decision.error);

  const contextData = contextQuery.data;
  const context: OAuthContext | undefined =
    contextData?.stage === 'context' ? contextData : undefined;
  const shared = {
    context,
    user: session.user,
    sessionKey: session.sessionKey,
    isSwitchingAccount: session.switchAccount.isPending,
    isSubmitting: decision.isPending || decision.isSuccess,
    switchError: session.switchAccount.error,
    returnTo: `${location.pathname}${location.search}`,
  };

  if (contextQuery.isError) {
    return {
      state: {
        ...shared,
        status: 'error',
        message: getRequestErrorUserMessage(contextQuery.error),
        canRetry: canRetryOAuthRequest(contextQuery.error),
      } as const,
      actions,
    };
  }

  if (!context || redirectUrl) {
    return {state: {...shared, status: 'loading'} as const, actions};
  }

  if (authentication.status === 'loading') {
    return {state: {...shared, status: 'loading'} as const, actions};
  }

  if (authentication.status !== 'ready') {
    return {state: {...shared, context, ...authentication}, actions};
  }

  if (consentQuery.isError || (decision.isError && !canDecideAgain)) {
    return {
      state: {
        ...shared,
        status: 'error',
        message: getRequestErrorUserMessage(decision.error ?? consentQuery.error),
        // Restarting prepares a fresh transaction, which can recover an expired
        // or invalid decision even when repeating that POST would fail.
        canRetry: decision.isError || canRetryOAuthRequest(consentQuery.error),
      } as const,
      actions,
    };
  }

  if (reauthenticate && session.switchAccount.isError) {
    return {
      state: {
        ...shared,
        switchError: null,
        status: 'error',
        message: getRequestErrorUserMessage(session.switchAccount.error),
        canRetry: true,
      } as const,
      actions,
    };
  }

  if (consent?.stage !== 'consent') {
    return {state: {...shared, status: 'loading'} as const, actions};
  }

  const preparedConsent: AuthorizationConsent = consent;

  return {
    state: {
      ...shared,
      context,
      status: autoApprove && !canDecideAgain ? 'submitting' : 'consent',
      consent: preparedConsent,
      needsSignIn,
      busy:
        decision.isPending ||
        decision.isSuccess ||
        session.switchAccount.isPending ||
        session.hasLoggedOut,
    } as const,
    actions,
  };
}
