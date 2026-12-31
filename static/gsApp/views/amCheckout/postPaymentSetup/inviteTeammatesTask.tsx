import inviteTeammatesIllustration from 'sentry-images/checkout/invite-teammates.png';

import {Stack} from '@sentry/scraps/layout';

import {openInviteMembersModal} from 'sentry/actionCreators/modal';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

import {
  SetupTaskButton,
  SetupTaskCard,
  SetupTaskIllustration,
  SetupTaskManageLink,
} from './setupTaskCard';

const ILLUSTRATION_PLACEMENT = {
  width: '434px',
  height: '191px',
  top: '4px',
  left: '-49px',
  cssTransform: 'scaleX(-1) rotate(20.18deg)',
} as const;

interface InviteTeammatesTaskProps {
  /**
   * Whether the org has members besides the person who paid, pending invites included.
   */
  hasTeammates: boolean;
  isPrimary: boolean;
}

export function InviteTeammatesTask({hasTeammates, isPrimary}: InviteTeammatesTaskProps) {
  const organization = useOrganization();
  const openInvite = () =>
    openInviteMembersModal({
      source: 'post_payment_setup',
      // The card follows the member count, so reload it once invites go out.
      onInvitesSent: () => SubscriptionStore.loadData(organization.slug),
    });

  return (
    <SetupTaskCard
      task="invite"
      illustration={
        <SetupTaskIllustration
          src={inviteTeammatesIllustration}
          {...ILLUSTRATION_PLACEMENT}
        />
      }
      description={t(
        'Bring your team into Sentry so everyone can see, investigate and fix issues.'
      )}
      learnMoreUrl="https://docs.sentry.io/organization/membership/"
    >
      {hasTeammates ? (
        <Stack gap="md">
          <SetupTaskManageLink to={`/settings/${organization.slug}/members/`}>
            {t('Manage members')}
          </SetupTaskManageLink>
          <SetupTaskButton isPrimary={isPrimary} isDone onClick={openInvite}>
            {t('Add another member')}
          </SetupTaskButton>
        </Stack>
      ) : (
        <SetupTaskButton isPrimary={isPrimary} onClick={openInvite}>
          {t('Invite Teammates')}
        </SetupTaskButton>
      )}
    </SetupTaskCard>
  );
}
