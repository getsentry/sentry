import styled from '@emotion/styled';
import {IconBusiness} from '@sentry/icons/business';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconWarning} from '@sentry/icons/warning';

import {Link} from '@sentry/scraps/link';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tct} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {OrganizationContext} from 'sentry/utils/organizationContext';

import {SubscriptionLoadingFallback} from 'getsentry/components/subscriptionLoadingFallback';
import {TrialStarter} from 'getsentry/components/trialStarter';
import {UpgradeOrTrialButton} from 'getsentry/components/upgradeOrTrialButton';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import type {Subscription} from 'getsentry/types';
import {getTrialLength, hasJustStartedPlanTrial, isTrial} from 'getsentry/utils/billing';

type MemberInviteProps = {
  children: (opts: {
    canSend: boolean;
    isOverMemberLimit: boolean;
    sendInvites: () => void;
    headerInfo?: React.ReactNode;
  }) => React.ReactElement;
  onSendInvites: () => void;
  organization: Organization;
  willInvite: boolean;
};

type TrialStarterRenderProps = Parameters<
  React.ComponentProps<typeof TrialStarter>['children']
>[0];

type TrialHeaderInfoProps = Pick<
  TrialStarterRenderProps,
  'trialStarting' | 'trialStarted' | 'trialFailed'
> & {
  canTrial: Subscription['canTrial'];
  isOverMemberLimit: boolean;
  organization: Organization;
  subscription: Subscription;
  totalLicenses: Subscription['totalLicenses'];
  trialLength: ReturnType<typeof getTrialLength>;
};

function TrialHeaderInfo({
  canTrial,
  isOverMemberLimit,
  organization,
  subscription,
  totalLicenses,
  trialLength,
  trialStarting,
  trialStarted,
  trialFailed,
}: TrialHeaderInfoProps) {
  const allowedToStartTrial = organization.access.includes('org:billing');
  const isExpired = !canTrial && !isTrial(subscription);
  const trialStartText = t('Start your %s day Business Plan trial today!', trialLength);

  const upgradeOrTrialButton = (
    <UpgradeOrTrialButton
      source="member_invite_modal"
      subscription={subscription}
      organization={organization}
      upgradePriority="secondary"
    />
  );

  if (isOverMemberLimit) {
    return (
      <TrialInfo status="error">
        <IconWarning />
        {tct(
          'You have reached your [totalLicenses] member limit. Upgrade to invite more members.',
          {totalLicenses}
        )}
        {upgradeOrTrialButton}
      </TrialInfo>
    );
  }

  // hasJustStartedPlanTrial based on isTrial (plan is a trial plan) and isTrialStarted which comes from updating the subscription after a trial, trialStarted comes from the trial starter widget
  if (hasJustStartedPlanTrial(subscription) || trialStarted) {
    return (
      <TrialInfo status="success">
        <IconCheckmark />
        {t('Your %s day Business Plan Trial has been activated!', trialLength)}
      </TrialInfo>
    );
  }
  if (isExpired) {
    return (
      <TrialInfo status="error">
        <IconWarning />
        {t(
          'Your %s day Business Plan Trial has expired. Upgrade to invite more members.',
          trialLength
        )}
        {upgradeOrTrialButton}
      </TrialInfo>
    );
  }
  if (trialStarting) {
    return (
      <TrialInfo>
        <LoadingIndicator mini relative size={16} />
        {trialStartText}
      </TrialInfo>
    );
  }
  if (trialFailed) {
    return (
      <TrialInfo status="error">
        <IconWarning />
        {tct(
          `There was a problem starting your trial. Check your
       [settings:subscription settings].`,
          {settings: <Link to={`/settings/${organization.slug}/billing/`} />}
        )}
      </TrialInfo>
    );
  }
  if (!allowedToStartTrial) {
    return (
      <TrialInfo status="error">
        <IconWarning />
        {t(
          `You do not have permission to upgrade or start a trial to invite
       members. Contact your organization owner or billing manager.`
        )}
        {upgradeOrTrialButton}
      </TrialInfo>
    );
  }
  return (
    <TrialInfo>
      <IconBusiness size="md" />
      {trialStartText}
      {upgradeOrTrialButton}
    </TrialInfo>
  );
}

function MemberInviteModalCustomizationContent({
  organization,
  willInvite,
  onSendInvites,
  children,
  subscription,
}: MemberInviteProps & {subscription: Subscription}) {
  const {totalMembers, canTrial, totalLicenses} = subscription;
  const usedSeats = totalMembers ?? 0;
  const isOverMemberLimit = totalLicenses > 0 && usedSeats >= totalLicenses;

  const renderPassthrough = () =>
    children({sendInvites: onSendInvites, canSend: true, isOverMemberLimit});

  // We don't need to do anything if the modal isn't going to actually sent
  // member invites.
  if (!willInvite) {
    return renderPassthrough();
  }

  const trialStarterRenderer = ({
    trialStarting,
    trialStarted,
    trialFailed,
  }: TrialStarterRenderProps) => {
    // maxMembers is null for paid plans
    const hasSeats = !totalLicenses || usedSeats < totalLicenses;

    // If we just started the trial continue rendering the trial banner in the modal header.
    if (!(hasJustStartedPlanTrial(subscription) && trialStarted) && hasSeats) {
      return renderPassthrough();
    }

    const trialLength = getTrialLength(organization);
    return children({
      headerInfo: (
        <TrialHeaderInfo
          canTrial={canTrial}
          isOverMemberLimit={isOverMemberLimit}
          organization={organization}
          subscription={subscription}
          totalLicenses={totalLicenses}
          trialLength={trialLength}
          trialStarting={trialStarting}
          trialStarted={trialStarted}
          trialFailed={trialFailed}
        />
      ),
      canSend: true,
      sendInvites: onSendInvites,
      isOverMemberLimit,
    });
  };

  return (
    <TrialStarter
      organization={organization}
      source="invite_modal"
      onTrialStarted={onSendInvites}
    >
      {trialStarterRenderer}
    </TrialStarter>
  );
}

const TrialInfo = styled('div')<{status?: string}>`
  display: grid;
  min-height: 50px;
  grid-template-columns: 20px 1fr max-content;
  gap: ${p => p.theme.space.lg};
  padding: ${p => p.theme.space.lg};
  margin: ${p => p.theme.space.xl} 0;
  align-items: center;
  font-size: ${p => p.theme.font.size.md};
  background: ${p => p.theme.tokens.background.secondary};
  border-radius: ${p => p.theme.radius['2xs']};
  ${p => p.status === 'error' && `color: ${p.theme.colors.red400}`};

  > :first-child {
    justify-self: center;
    ${p => p.status === 'success' && `color: ${p.theme.colors.green400}`};
  }
`;

export function MemberInviteModalCustomization(props: MemberInviteProps) {
  const subscription = useSubscription({organization: props.organization});

  if (!subscription) {
    return <SubscriptionLoadingFallback organization={props.organization} />;
  }

  return (
    <OrganizationContext value={props.organization}>
      <MemberInviteModalCustomizationContent {...props} subscription={subscription} />
    </OrganizationContext>
  );
}
