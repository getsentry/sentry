import {Fragment, useCallback, useEffect, useRef, useState} from 'react';
import {useMutation, useQuery} from '@tanstack/react-query';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {logout} from 'sentry/actionCreators/account';
import {
  getBoostrapTeamsQueryOptions,
  getBootstrapOrganizationQueryOptions,
  getBootstrapProjectsQueryOptions,
} from 'sentry/bootstrap/bootstrapRequests';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Override} from 'sentry/components/override';
import {WebAuthn} from 'sentry/components/webAuthn';
import {ErrorCodes} from 'sentry/constants/superuserAccessErrors';
import {t} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import type {Authenticator} from 'sentry/types/auth';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {useApi} from 'sentry/utils/useApi';
import {useParams} from 'sentry/utils/useParams';
import {useUser} from 'sentry/utils/useUser';

type AuthPayload = {
  challenge?: string;
  isSuperuserModal?: boolean;
  isSuperuserOrgAuth?: boolean;
  orgSlug?: string;
  password?: string;
  response?: string;
  superuserAccessCategory?: string;
  superuserOrgSlug?: string;
  superuserReason?: string;
};

type AccessDetails = {superuserAccessCategory: string; superuserReason: string};

type SuperuserStep = {step: 'access'} | {access: AccessDetails; step: 'webauthn'};

type Props = Pick<ModalRenderProps, 'Body' | 'Footer' | 'Header'> & {
  closeModal: () => void;
  accessMode?: 'sudo' | 'superuser' | 'staff';
  /**
   * Org slug for per-org authorization. When set, the modal shows a
   * lightweight category + reason form instead of the full U2F flow.
   */
  orgSlug?: string;
  /**
   * expects a function that returns a Promise
   */
  retryRequest?: () => Promise<any>;
};

const passwordSchema = z.object({password: z.string()});

const accessSchema = z.object({
  superuserAccessCategory: z.string().min(1, t('Select an access category')),
  superuserReason: z
    .string()
    .trim()
    .min(4, t('Enter a reason of at least 4 characters'))
    .max(128, t('Reason must be 128 characters or fewer')),
});

function getErrorType(err: RequestError): ErrorCodes {
  const detail = err.responseJSON?.detail;
  const code = detail !== null && typeof detail === 'object' ? detail.code : undefined;

  switch (err.status) {
    case 403:
      return code === 'no_u2f'
        ? ErrorCodes.NO_AUTHENTICATOR
        : ErrorCodes.INVALID_PASSWORD;
    case 401:
      return ErrorCodes.INVALID_SSO_SESSION;
    case 400:
      return ErrorCodes.INVALID_ACCESS_CATEGORY;
    default:
      return ErrorCodes.UNKNOWN_ERROR;
  }
}

export function SudoModal({Header, ...props}: Props) {
  // Render the header here, outside the per-state wrappers in SudoModalContent,
  // so it keeps its DOM node, and focus on its close button, while the content
  // changes.
  return (
    <Fragment>
      <Header
        title={
          props.accessMode === 'staff'
            ? t('Admin access')
            : t('Confirm Password to Continue')
        }
      />
      <SudoModalContent {...props} />
    </Fragment>
  );
}

function SudoModalContent({
  closeModal,
  accessMode = 'sudo',
  orgSlug: targetOrgSlug,
  retryRequest,
  Body,
  Footer,
}: Omit<Props, 'Header'>) {
  const user = useUser();
  const params = useParams<{orgId?: string}>();
  const api = useApi();
  const isOrgAuth = !!targetOrgSlug;
  const isSuperuser = accessMode === 'superuser';
  const isStaff = accessMode === 'staff';

  const [errorType, setErrorType] = useState<ErrorCodes>();
  const [superuserStep, setSuperuserStep] = useState<SuperuserStep>({step: 'access'});

  const disableU2FForSUForm = ConfigStore.get('disableU2FForSUForm');

  const orgSlug = params.orgId ?? null;
  // We have to wait for these requests to finish before we can sudo, otherwise
  // we'll overwrite the session cookie with a stale one.
  // Not sharing the bootstrap hooks to avoid mutating the store.
  const {isFetching: isOrganizationFetching} = useQuery(
    getBootstrapOrganizationQueryOptions(orgSlug)
  );
  const {isFetching: isTeamsFetching} = useQuery(getBoostrapTeamsQueryOptions(orgSlug));
  const {isFetching: isProjectsFetching} = useQuery(
    getBootstrapProjectsQueryOptions(orgSlug)
  );
  // Org-auth mode doesn't re-authenticate — it adds an org authorization to
  // the existing session, so there's no risk of overwriting the session cookie.
  // Skip the bootstrap gate to avoid deadlock: those queries also 403 on the
  // unauthorized org and would keep the modal in a loading state forever.
  const bootstrapIsPending =
    !isOrgAuth && (isOrganizationFetching || isTeamsFetching || isProjectsFetching);

  // XXX(epurkhiser): Using isFetchedAfterMount here since the WebAuthn
  // authenticator will always produce a new challenge. We don't want to render
  // the WebAuthnAssert and then re-render with a different challenge, causing
  // the prompt to trigger twice.
  const {
    data: authenticators = [],
    isFetching: authenticatorsFetching,
    isFetchedAfterMount: authenticatorsLoaded,
  } = useQuery({
    ...apiOptions.as<Authenticator[]>()('/authenticators/', {staleTime: 0}),
    // Fetch authenticators after preload requests to avoid overwriting session cookie
    enabled: !bootstrapIsPending && !(isStaff && disableU2FForSUForm),
    retry: false,
    // Immeditealy refetch authenticators on window / tab focus. If a user had
    // multiple tabs open and required authentication in any other tabs we may
    // have stomped the session state the request sets, and will need to reload
    // session state immediately.
    refetchOnWindowFocus: true,
  });

  const handleSuccess = useCallback(() => {
    // Elevated sessions change bootstrap permissions and the available cells,
    // so reload, unless there's an interrupted write to finish first.
    if (!retryRequest && (isOrgAuth || isSuperuser || isStaff)) {
      testableWindowLocation.reload();
      return;
    }

    if (!retryRequest) {
      closeModal();
      return;
    }

    retryRequest().then(closeModal);
  }, [closeModal, isOrgAuth, isStaff, isSuperuser, retryRequest]);

  const handleError = useCallback((err: unknown) => {
    setErrorType(
      err instanceof RequestError ? getErrorType(err) : ErrorCodes.UNKNOWN_ERROR
    );
    // Return a superuser flow to the access step so the error is visible.
    setSuperuserStep(currentStep =>
      currentStep.step === 'access' ? currentStep : {step: 'access'}
    );
  }, []);

  const {mutateAsync: authenticate} = useMutation({
    mutationFn: (data: AuthPayload) =>
      fetchMutation({
        method: 'PUT',
        url: isStaff ? getApiUrl('/staff-auth/') : getApiUrl('/auth/'),
        data,
      }),
    onSuccess: handleSuccess,
    onError: handleError,
  });

  const passwordForm = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {password: ''},
    validators: {onDynamic: passwordSchema},
    onSubmit: async ({value}) => {
      try {
        await authenticate({
          isSuperuserModal: isSuperuser,
          ...(user.hasPasswordAuth ? {password: value.password} : {}),
        });
      } catch {
        passwordForm.reset();
      }
    },
  });

  const superuserForm = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {superuserAccessCategory: '', superuserReason: ''},
    validators: {onDynamic: accessSchema},
    onSubmit: async ({value}) => {
      const access = accessSchema.parse(value);

      if (targetOrgSlug) {
        try {
          await authenticate({
            isSuperuserOrgAuth: true,
            orgSlug: targetOrgSlug,
            ...access,
          });
        } catch {
          superuserForm.reset();
        }
        return;
      }

      if (!disableU2FForSUForm) {
        // Without an authenticator the webauthn step has nothing to render.
        if (!authenticators.length) {
          setErrorType(ErrorCodes.NO_AUTHENTICATOR);
          return;
        }

        setErrorType(undefined);
        setSuperuserStep({step: 'webauthn', access});
        return;
      }

      // Starting a superuser session doesn't authorize the current org by
      // itself. Without the slug, the post-login reload 403s on the org and
      // prompts for the same access reason again.
      try {
        await authenticate({
          isSuperuserModal: true,
          ...access,
          ...(orgSlug ? {superuserOrgSlug: orgSlug} : {}),
        });
      } catch {
        superuserForm.reset();
      }
    },
  });

  const webAuthnAccess =
    superuserStep.step === 'webauthn' ? superuserStep.access : undefined;

  const staffAutoSubmitted = useRef(false);
  useEffect(() => {
    if (
      !isStaff ||
      !disableU2FForSUForm ||
      bootstrapIsPending ||
      staffAutoSubmitted.current
    ) {
      return;
    }

    staffAutoSubmitted.current = true;
    authenticate({}).catch(() => {});
  }, [authenticate, bootstrapIsPending, disableU2FForSUForm, isStaff]);

  const handleWebAuthn = useCallback(
    async (data: {challenge: string; response: string}) => {
      const payload: AuthPayload = {...data, isSuperuserModal: isSuperuser};
      if (webAuthnAccess) {
        payload.superuserAccessCategory = webAuthnAccess.superuserAccessCategory;
        payload.superuserReason = webAuthnAccess.superuserReason;
        if (orgSlug) {
          payload.superuserOrgSlug = orgSlug;
        }
      }
      // It's ok to throw from here, u2fInterface will handle it.
      await authenticate(payload);
    },
    [authenticate, isSuperuser, orgSlug, webAuthnAccess]
  );

  const getAuthLoginPath = (): string => {
    const authLoginPath = `/auth/login/?next=${encodeURIComponent(window.location.href)}`;
    const {superuserUrl} = window.__initialData.links;
    if (window.__initialData?.customerDomain && superuserUrl) {
      return `${superuserUrl.replace(/\/+$/, '')}${authLoginPath}`;
    }
    return authLoginPath;
  };

  // Resolved at render time so it reports even when validation blocks submission.
  const noAuthenticator =
    (isStaff || isSuperuser) &&
    !disableU2FForSUForm &&
    authenticatorsLoaded &&
    !authenticators.length;
  const resolvedErrorType =
    errorType ?? (noAuthenticator ? ErrorCodes.NO_AUTHENTICATOR : undefined);

  // An expired SSO session is terminal: redirect to re-auth.
  const ssoExpired = resolvedErrorType === ErrorCodes.INVALID_SSO_SESSION;
  useEffect(() => {
    if (ssoExpired) {
      logout(api, {redirectUrl: getAuthLoginPath()});
    }
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [api, ssoExpired]);

  const isSelfHosted = ConfigStore.get('isSelfHosted');
  const validateSUForm = ConfigStore.get('validateSUForm');

  if (ssoExpired) {
    return (
      <Fragment>
        <Body />
      </Fragment>
    );
  }

  if (isStaff) {
    return (
      <Fragment>
        <Body>
          <Stack gap="xl">
            {resolvedErrorType && <Alert variant="danger">{resolvedErrorType}</Alert>}
            {disableU2FForSUForm ? (
              errorType ? (
                <Button onClick={() => authenticate({}).catch(() => {})}>
                  {t('Try again')}
                </Button>
              ) : (
                <LoadingIndicator />
              )
            ) : authenticatorsLoaded ? (
              authenticators.length > 0 ? (
                <WebAuthn
                  mode="sudo"
                  authenticators={authenticators}
                  onWebAuthn={handleWebAuthn}
                />
              ) : null
            ) : (
              <LoadingIndicator />
            )}
          </Stack>
        </Body>
      </Fragment>
    );
  }

  if (
    !isOrgAuth &&
    (authenticatorsFetching || !authenticatorsLoaded || bootstrapIsPending)
  ) {
    return (
      <Fragment>
        <Body>
          <LoadingIndicator />
        </Body>
      </Fragment>
    );
  }

  const errorAlert = resolvedErrorType ? (
    <Alert variant="danger">{resolvedErrorType}</Alert>
  ) : null;

  if (
    (!user.hasPasswordAuth && authenticators.length === 0) ||
    (isSuperuser && !isSelfHosted && validateSUForm) ||
    isOrgAuth
  ) {
    const introText = isOrgAuth
      ? t('Please provide a reason for accessing this organization.')
      : isSuperuser
        ? t(
            'You are attempting to access a resource that requires superuser access, please re-authenticate as a superuser.'
          )
        : t('You will need to reauthenticate to continue');

    if (!isSuperuser && !isOrgAuth) {
      return (
        <Fragment>
          <Body>
            <Stack gap="xl">
              <Text as="p">{introText}</Text>
              {errorAlert}
            </Stack>
          </Body>
          <Footer>
            <LinkButton variant="primary" href={getAuthLoginPath()}>
              {t('Continue')}
            </LinkButton>
          </Footer>
        </Fragment>
      );
    }

    const isAccessStep = superuserStep.step === 'access';

    return (
      <superuserForm.AppForm form={superuserForm}>
        <Body>
          <Stack gap="xl">
            <Text as="p">{introText}</Text>
            {errorAlert}
            {!isSelfHosted && isAccessStep && (
              <Fragment>
                <superuserForm.AppField name="superuserAccessCategory">
                  {field => (
                    <field.RadioGroup
                      value={field.state.value}
                      onChange={field.handleChange}
                    >
                      {({Item}) => (
                        <field.Layout.Stack
                          label={t('Categories of Superuser Access')}
                          required
                        >
                          <Override
                            name="component:superuser-access-category"
                            RadioItem={Item}
                          />
                        </field.Layout.Stack>
                      )}
                    </field.RadioGroup>
                  )}
                </superuserForm.AppField>
                <superuserForm.AppField name="superuserReason">
                  {field => (
                    <field.Layout.Stack label={t('Reason for Access')} required>
                      <field.Input
                        maxLength={128}
                        minLength={4}
                        placeholder={t('e.g. disabling SSO enforcement')}
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Stack>
                  )}
                </superuserForm.AppField>
              </Fragment>
            )}
            {!isSelfHosted && !isAccessStep && (
              <WebAuthn
                mode="sudo"
                authenticators={authenticators}
                onWebAuthn={handleWebAuthn}
              />
            )}
          </Stack>
        </Body>
        <Footer>
          {isAccessStep ? (
            <Flex width="100%" justify="between" align="center" gap="md">
              {/* Not a submit button: as the first submit button in the form,
                  pressing Enter in the reason field would trigger it and
                  overwrite the typed reason with the COPS/CSM preset. */}
              <superuserForm.Subscribe selector={state => state.isSubmitting}>
                {isSubmitting => (
                  <Button
                    variant="secondary"
                    disabled={isSubmitting}
                    onClick={() => {
                      superuserForm.setFieldValue('superuserAccessCategory', 'cops_csm');
                      superuserForm.setFieldValue('superuserReason', 'COPS and CSM use');
                      superuserForm.handleSubmit();
                    }}
                  >
                    {t('COPS/CSM')}
                  </Button>
                )}
              </superuserForm.Subscribe>
              <superuserForm.SubmitButton>{t('Continue')}</superuserForm.SubmitButton>
            </Flex>
          ) : (
            <Flex width="100%" justify="between" align="center" gap="md">
              <Button
                variant="transparent"
                onClick={() => {
                  superuserForm.reset();
                  setErrorType(undefined);
                  setSuperuserStep({step: 'access'});
                }}
              >
                {t('Change reason')}
              </Button>
              <superuserForm.SubmitButton>
                {t('Re-authenticate')}
              </superuserForm.SubmitButton>
            </Flex>
          )}
        </Footer>
      </superuserForm.AppForm>
    );
  }

  return (
    <passwordForm.AppForm form={passwordForm}>
      <Body>
        <Stack gap="xl">
          <Text as="p">
            {isSuperuser
              ? t(
                  'You are attempting to access a resource that requires superuser access, please re-authenticate as a superuser.'
                )
              : t('Help us keep your account safe by confirming your identity.')}
          </Text>
          {errorAlert}
          {user.hasPasswordAuth && (
            <passwordForm.AppField name="password">
              {field => (
                <field.Layout.Stack label={t('Password')}>
                  <field.Password
                    value={field.state.value}
                    onChange={field.handleChange}
                    autoComplete="current-password"
                    autoFocus
                  />
                </field.Layout.Stack>
              )}
            </passwordForm.AppField>
          )}
          <WebAuthn
            mode="sudo"
            authenticators={authenticators}
            onWebAuthn={handleWebAuthn}
          />
        </Stack>
      </Body>
      <Footer>
        <passwordForm.SubmitButton>{t('Confirm Password')}</passwordForm.SubmitButton>
      </Footer>
    </passwordForm.AppForm>
  );
}
