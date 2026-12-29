import {useEffect} from 'react';
import {useLocation} from 'react-router';
import {useMutation, useQuery} from '@tanstack/react-query';

import {Container} from '@sentry/scraps/layout';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {NarrowLayout} from 'sentry/components/narrowLayout';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {parse} from 'sentry/utils/url/qs';
import {useParams} from 'sentry/utils/useParams';

import {SetupWizard} from './index';
import type {WizardSession} from './types';
import {WizardError} from './wizardError';
import {WizardPreselectionConfirm} from './wizardPreselectionConfirm';

function WizardSessionContent({hash}: {hash: string}) {
  const {search} = useLocation();
  const query = parse(search);
  const session = useQuery({
    ...apiOptions.as<WizardSession>()('/wizard/$wizardHash/session/', {
      path: {wizardHash: hash},
      query,
      staleTime: 0,
    }),
    retry: false,
    refetchOnWindowFocus: false,
  });
  const organizationSlug =
    typeof query.org_slug === 'string' ? query.org_slug : undefined;
  const projectSlug =
    typeof query.project_slug === 'string' ? query.project_slug : undefined;
  const {
    mutate: initialize,
    data: initializedSession,
    isPending: isInitializing,
    isError: isInitializationError,
  } = useMutation({
    mutationFn: () =>
      fetchMutation<WizardSession>({
        url: getApiUrl('/wizard/$wizardHash/session/', {path: {wizardHash: hash}}),
        method: 'POST',
        data: {organizationSlug, projectSlug},
      }),
  });

  const state = initializedSession ?? session.data;

  useEffect(() => {
    if (state?.status === 'unauthenticated') {
      testableWindowLocation.assign(state.redirectUrl);
    }
  }, [state]);

  if (session.isError || isInitializationError) {
    return (
      <WizardError
        message={t('Failed to load wizard session')}
        onRetry={() => (isInitializationError ? initialize() : session.refetch())}
      />
    );
  }

  if (!state || state.status === 'unauthenticated' || isInitializing) {
    return <LoadingIndicator />;
  }

  if (state.status === 'expired') {
    return (
      <WizardError message={t('This setup session has expired. Run the wizard again.')} />
    );
  }

  // When an org and project are preselected via the URL, connecting mints an
  // auth token and hands it to the terminal session. Require an explicit
  // confirmation before that happens: visiting the page must not be enough.
  // Once initialization has been attempted, fall through to project selection
  // so an unresolved preselection can still be corrected by hand.
  if (
    state.status === 'pending' &&
    organizationSlug &&
    projectSlug &&
    initializedSession === undefined
  ) {
    return (
      <WizardPreselectionConfirm
        organizationSlug={organizationSlug}
        projectSlug={projectSlug}
        onConfirm={() => initialize()}
      />
    );
  }

  return <SetupWizard hash={hash} enableProjectSelection={state.status === 'pending'} />;
}

export default function SetupWizardRoute() {
  const {wizardHash} = useParams<{wizardHash: string}>();

  return (
    <SentryDocumentTitle title={t('Setup Wizard')}>
      <NarrowLayout>
        {/* NarrowLayout's content box has no bottom padding */}
        <Container paddingBottom="2xl">
          <WizardSessionContent key={wizardHash} hash={wizardHash} />
        </Container>
      </NarrowLayout>
    </SentryDocumentTitle>
  );
}
