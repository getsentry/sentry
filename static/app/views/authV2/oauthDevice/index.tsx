import {useTheme} from '@emotion/react';
import {AnimatePresence, motion} from 'motion/react';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {OTPInput} from '@sentry/scraps/input';
import {Container, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {AccountBadge} from 'sentry/views/authV2/components/accountBadge';
import {ApplicationSummary} from 'sentry/views/authV2/oauth/applicationSummary';
import {AuthorizeAsCard} from 'sentry/views/authV2/oauth/authorizeAsCard';
import {ConsentActions} from 'sentry/views/authV2/oauth/consentActions';
import {OAuthAccountFlow} from 'sentry/views/authV2/oauth/oauthAccountFlow';
import {OAuthFlowTransition} from 'sentry/views/authV2/oauth/oauthFlowTransition';
import {OAuthLayout} from 'sentry/views/authV2/oauth/oauthLayout';
import {OrganizationConsentCard} from 'sentry/views/authV2/oauth/organizationConsentCard';
import {useOAuthOrganization} from 'sentry/views/authV2/oauth/useOAuthOrganization';
import {useOAuthServiceAccount} from 'sentry/views/authV2/oauth/useOAuthServiceAccount';
import {useAuthPageLoading} from 'sentry/views/authV2/useAuthPageLoading';
import {getServiceAccountUrl} from 'sentry/views/settings/organizationServiceAccounts/paths';

import {useOAuthDeviceFlow} from './useOAuthDeviceFlow';

export default function OAuthDevice() {
  const {state, actions} = useOAuthDeviceFlow();
  const {organization, onChange: onOrganizationChange} = useOAuthOrganization(
    state.status === 'consent' ? state.consent.organizationOptions : [],
    state.status === 'consent' ? state.sessionKey : undefined
  );
  const serviceAccount = useOAuthServiceAccount({
    consentKey: state.status === 'consent' ? state.sessionKey : undefined,
    organizations:
      state.status === 'consent'
        ? (state.consent.serviceAccountOrganizationOptions ?? [])
        : [],
    scopes: state.context?.scopes ?? [],
    scopedOrganization: state.context?.application.requiresOrgLevelAccess
      ? organization
      : undefined,
  });
  const theme = useTheme();
  useAuthPageLoading(false);

  return (
    <OAuthLayout>
      <OAuthFlowTransition
        step={state.status === 'code-entry' ? 'code-entry' : 'authorization'}
      >
        {state.context && (
          <Stack gap="sm">
            <Text as="p" size="sm" variant="muted" align="left">
              {t("You're authorizing…")}
            </Text>
            <ApplicationSummary
              context={state.context}
              userCode={state.context.userCode}
            />
          </Stack>
        )}
        <OAuthFlowTransition step={state.status}>
          {state.status === 'code-entry' && (
            <Stack gap="xl" align="center">
              <Text as="p" align="center">
                {t('Enter the code shown on your device.')}
              </Text>
              <OTPInput
                aria-label={t('Device code')}
                format="AAAA-AAAA"
                uppercase
                defaultValue={state.userCode.replace(/-/g, '').toUpperCase()}
                disabled={state.isPreparingCode}
                onComplete={actions.enterCode}
              />
              <AnimatePresence>
                {state.message && (
                  <MotionContainer
                    width="100%"
                    key={state.message}
                    initial={{y: 10, opacity: 0}}
                    animate={{y: 0, opacity: 1}}
                    exit={{y: 10, opacity: 0}}
                    transition={theme.motion.framer.smooth.moderate}
                  >
                    <Alert variant="danger">{state.message}</Alert>
                  </MotionContainer>
                )}
              </AnimatePresence>
            </Stack>
          )}
          {state.user?.id && ['consent', 'error'].includes(state.status) && (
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
            <Alert variant="danger">
              {getRequestErrorUserMessage(state.switchError)}
            </Alert>
          )}
          {state.status === 'authentication' && (
            <OAuthAccountFlow
              application={state.context.application}
              authConfig={state.authConfig}
              isPreparingConsent={state.isPreparingConsent}
              onAuthenticated={actions.onAuthenticated}
              returnTo={state.returnTo}
              signupReferrer="oauth-device"
            />
          )}
          {state.status === 'consent' && (
            <form
              onSubmit={event => {
                event.preventDefault();
                if (serviceAccount.active) {
                  actions.decide(
                    'approve',
                    serviceAccount.organization?.id,
                    serviceAccount.selected?.id
                  );
                } else {
                  actions.decide('approve', organization?.id);
                }
              }}
            >
              <Stack gap="lg">
                {state.context.application.requiresOrgLevelAccess && organization && (
                  <Stack gap="sm">
                    <Text as="p" size="sm" variant="muted" align="left">
                      {t('With access only to…')}
                    </Text>
                    <OrganizationConsentCard
                      organization={organization}
                      organizations={state.consent.organizationOptions}
                      disabled={state.busy}
                      onChange={onOrganizationChange}
                    />
                  </Stack>
                )}
                {serviceAccount.available && (
                  <AuthorizeAsCard
                    disabled={state.busy}
                    organizationScoped={state.context.application.requiresOrgLevelAccess}
                    serviceAccount={serviceAccount}
                  />
                )}
                <ConsentActions
                  application={state.context.application}
                  busy={state.isSubmitting}
                  disabled={state.busy}
                  canApprove={
                    serviceAccount.active
                      ? !!serviceAccount.selected
                      : !state.context.application.requiresOrgLevelAccess ||
                        !!organization
                  }
                  onDeny={() => actions.decide('deny')}
                  serviceAccountUrl={
                    serviceAccount.organization && serviceAccount.selected
                      ? getServiceAccountUrl(
                          serviceAccount.organization.slug,
                          serviceAccount.selected.id
                        )
                      : undefined
                  }
                />
              </Stack>
            </form>
          )}
          {state.status === 'complete' && (
            <Alert
              variant={state.outcome === 'approved' ? 'success' : 'warning'}
              showIcon={false}
            >
              {state.outcome === 'approved'
                ? t('Application authorized. Return to your device to continue.')
                : t('Authorization denied. You can close this window.')}
            </Alert>
          )}
          {state.status === 'error' && <Alert variant="danger">{state.message}</Alert>}
          {state.status === 'error' && state.canRetry && (
            <Button onClick={actions.retry}>{t('Start over')}</Button>
          )}
        </OAuthFlowTransition>
      </OAuthFlowTransition>
    </OAuthLayout>
  );
}

const MotionContainer = motion.create(Container);
