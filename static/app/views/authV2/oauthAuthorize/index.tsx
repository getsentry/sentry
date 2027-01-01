import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {SignInAgainAlert} from 'sentry/components/tokenOrganizations/signInAgainAlert';
import {t} from 'sentry/locale';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {AccountBadge} from 'sentry/views/authV2/components/accountBadge';
import {ApplicationSummary} from 'sentry/views/authV2/oauth/applicationSummary';
import {ConsentActions} from 'sentry/views/authV2/oauth/consentActions';
import {
  ConsentOrganizations,
  useConsentOrganizations,
} from 'sentry/views/authV2/oauth/consentOrganizations';
import {OAuthAccountFlow} from 'sentry/views/authV2/oauth/oauthAccountFlow';
import {OAuthFlowTransition} from 'sentry/views/authV2/oauth/oauthFlowTransition';
import {OAuthLayout} from 'sentry/views/authV2/oauth/oauthLayout';
import {useAuthPageLoading} from 'sentry/views/authV2/useAuthPageLoading';

import {useOAuthAuthorizeFlow} from './useOAuthAuthorizeFlow';

export default function OAuthAuthorize() {
  const {state, actions} = useOAuthAuthorizeFlow();
  const organizations = useConsentOrganizations({
    application: state.context?.application,
    consent: state.status === 'consent' ? state.consent : undefined,
    consentKey: state.status === 'consent' ? state.consent.transactionId : undefined,
    sessionKey: state.sessionKey,
    storageKey: state.returnTo,
    userId: state.user?.id,
  });
  const isLoading = state.status === 'loading' || state.status === 'submitting';
  useAuthPageLoading(isLoading);

  if (isLoading) {
    return null;
  }

  return (
    <OAuthLayout>
      {state.context && (
        <Stack gap="sm">
          <Text as="p" size="sm" variant="muted" align="left">
            {t("You're authorizing…")}
          </Text>
          <ApplicationSummary context={state.context} />
        </Stack>
      )}
      <OAuthFlowTransition step={state.status}>
        {state.context && state.user?.id && state.status !== 'authentication' && (
          <Stack gap="sm">
            <Text as="p" size="sm" variant="muted" align="left">
              {t('With your account…')}
            </Text>
            <AccountBadge
              user={state.user}
              isSwitchingAccount={state.isSwitchingAccount}
              disabled={state.isSubmitting}
              onSwitchAccount={actions.switchAccount}
            />
          </Stack>
        )}
        {state.switchError && (
          <Alert variant="danger">{getRequestErrorUserMessage(state.switchError)}</Alert>
        )}
        {state.status === 'authentication' && (
          <OAuthAccountFlow
            application={state.context.application}
            authConfig={state.authConfig}
            isPreparingConsent={state.isPreparingConsent}
            onAuthenticated={actions.onAuthenticated}
            returnTo={state.returnTo}
            signupReferrer="oauth-authorize"
          />
        )}
        {state.status === 'consent' && (
          <form
            onSubmit={event => {
              event.preventDefault();
              actions.decide('approve', organizations.chosen);
            }}
          >
            <Stack gap="lg">
              <ConsentOrganizations
                selection={organizations.selection}
                single={organizations.single}
                loading={organizations.loading}
                returnTo={state.returnTo}
                disabled={state.busy}
              />
              {state.needsSignIn && (
                <SignInAgainAlert
                  onSignIn={() => {
                    organizations.saveDraft();
                    actions.switchAccount();
                  }}
                />
              )}
              <ConsentActions
                application={state.context.application}
                busy={state.isSubmitting}
                disabled={state.busy}
                canApprove={organizations.canApprove}
                onDeny={() => actions.decide('deny')}
              />
            </Stack>
          </form>
        )}
        {state.status === 'error' && <Alert variant="danger">{state.message}</Alert>}
        {state.status === 'error' && state.canRetry && (
          <Button onClick={actions.retry}>{t('Start over')}</Button>
        )}
      </OAuthFlowTransition>
    </OAuthLayout>
  );
}
