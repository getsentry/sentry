import {Fragment, useEffect, useState} from 'react';
import {useNavigate} from 'react-router';
import styled from '@emotion/styled';
import {useMutation, useQuery} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Confirm} from '@sentry/scraps/confirm';
import {Grid, Stack, type GridProps} from '@sentry/scraps/layout';
import {toast} from '@sentry/scraps/toast';

import {redirectToRemainingOrganization} from 'sentry/actionCreators/organizations';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PageOverlay} from 'sentry/components/pageOverlay';
import {t, tct} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {useApi} from 'sentry/utils/useApi';
import {useParams} from 'sentry/utils/useParams';
import {OrganizationDropdown} from 'sentry/views/navigation/primary/organizationDropdown';
import {UserDropdown} from 'sentry/views/navigation/primary/userDropdown';

import {sendUpgradeRequest} from 'getsentry/actionCreators/upsell';
import {DeactivatedMember} from 'getsentry/components/features/illustrations/deactivatedMember';
import {SubscriptionLoadingFallback} from 'getsentry/components/subscriptionLoadingFallback';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import type {Subscription} from 'getsentry/types';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';

export function DisabledMemberView() {
  const {orgId} = useParams<{orgId: string}>();
  const {
    data: organization,
    isPending,
    isError,
    refetch,
  } = useQuery(
    apiOptions.as<Organization>()('/organizations/$organizationIdOrSlug/', {
      path: {organizationIdOrSlug: orgId},
      query: {detailed: '0', include_feature_flags: '1'},
      staleTime: 0,
    })
  );

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  return <DisabledMemberSubscriptionLoader organization={organization} />;
}

function DisabledMemberSubscriptionLoader({organization}: {organization: Organization}) {
  const subscription = useSubscription({organization});

  if (!subscription) {
    return <SubscriptionLoadingFallback organization={organization} />;
  }

  return (
    <DisabledMemberContent organization={organization} subscription={subscription} />
  );
}

type ContentProps = {organization: Organization; subscription: Subscription};

function DisabledMemberContent({organization, subscription}: ContentProps) {
  const {orgId} = useParams<{orgId: string}>();
  const navigate = useNavigate();
  const api = useApi({persistInFlight: true});
  const [requested, setRequested] = useState(false);

  useEffect(() => {
    trackGetsentryAnalytics('disabled_member_view.loaded', {organization, subscription});
  }, [organization, subscription]);

  const handleUpgradeRequestMutation = useMutation({
    mutationFn: () => sendUpgradeRequest({api, organization, type: 'disabledMember'}),
    onSuccess: () => {
      setRequested(true);
      trackGetsentryAnalytics('disabled_member_view.clicked_upgrade_request', {
        organization,
        subscription,
      });
    },
  });

  const handleLeaveMutation = useMutation({
    mutationFn: () => {
      return api.requestPromise(
        getApiUrl('/organizations/$organizationIdOrSlug/members/$memberId/', {
          path: {organizationIdOrSlug: organization.slug, memberId: 'me'},
        }),
        {method: 'DELETE', data: {}}
      );
    },
    onMutate: () => {
      toast.loading(t('Requesting\u2026'));
    },
    onSuccess: () => {
      trackGetsentryAnalytics('disabled_member_view.clicked_leave_org', {
        organization,
        subscription,
      });
      redirectToRemainingOrganization({navigate, orgId, removeOrg: true});
    },
    onError: () => {
      toast.error(t('Unable to leave organization'));
    },
  });

  const totalLicenses = subscription.totalLicenses;
  const orgName = organization.name;
  const requestButton = requested ? (
    <strong>{t('Requested!')}</strong>
  ) : (
    <Button
      onClick={() => handleUpgradeRequestMutation.mutate()}
      size="sm"
      variant="primary"
    >
      {t('Request Upgrade')}
    </Button>
  );
  return (
    <Stack flexGrow={1} minHeight="100vh">
      <MinimalistSidebar>
        {organization ? <OrganizationDropdown hideCurrentOrganizationLinks /> : null}
        {<UserDropdown />}
      </MinimalistSidebar>

      {organization && (
        <PageOverlay
          background={DeactivatedMember}
          customWrapper={TextWrapper}
          text={({Header, Body}) => (
            <Fragment>
              <Header>{t('Member Deactivated')}</Header>
              <Body>
                <p>
                  {tct(
                    '[firstSentence] Request an upgrade to our Team or Business Plan to get back to making software less bad.',
                    {
                      firstSentence:
                        totalLicenses > 1
                          ? tct(
                              '[orgName] is on a plan that supports only [totalLicenses] members.',
                              {
                                orgName: <strong>{organization.name}</strong>,
                                totalLicenses,
                              }
                            )
                          : tct('[orgName] is on a plan that supports only 1 member.', {
                              orgName: <strong>{organization.name}</strong>,
                            }),
                    }
                  )}
                </p>
                <DisabledMemberButtonBar gap="xl">
                  {requestButton}
                  <Confirm
                    onConfirm={() => handleLeaveMutation.mutate()}
                    message={tct('Are you sure you want to leave [orgName]?', {orgName})}
                  >
                    <Button size="sm" variant="danger">
                      {t('Leave')}
                    </Button>
                  </Confirm>
                </DisabledMemberButtonBar>
              </Body>
            </Fragment>
          )}
          positioningStrategy={({mainRect, anchorRect, wrapperRect}) => {
            // Vertically center within the anchor
            let y =
              (anchorRect.height - wrapperRect.height + 40) / 2 +
              anchorRect.y -
              mainRect.y;

            // move up text on mobile
            if (mainRect.width < 480) {
              y = y - 100;
            }

            // Align to the right of the anchor, avoid overflowing outside of the
            // page, the best we can do is start to overlap the illustration at
            // this point.
            let x = anchorRect.x - mainRect.x - wrapperRect.width;
            x = Math.max(30, x);

            return {x, y};
          }}
        />
      )}
    </Stack>
  );
}

const MinimalistSidebar = styled('div')`
  height: 60px;
  border-bottom: 1px solid ${p => p.theme.tokens.border.primary};
  background: ${p => p.theme.tokens.background.primary};
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-left: max(${p => p.theme.space.xl}, var(--safe-area-left, 0px));
  padding-right: max(${p => p.theme.space.xl}, var(--safe-area-right, 0px));
`;

const DisabledMemberButtonBar = styled((props: GridProps) => (
  <Grid flow="column" align="center" gap="md" {...props} />
))`
  max-width: fit-content;
`;

const TextWrapper = styled('div')`
  max-width: 500px;
  margin-right: 20px;
`;
