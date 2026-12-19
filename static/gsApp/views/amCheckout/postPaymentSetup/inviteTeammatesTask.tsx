import inviteTeammatesIllustration from 'sentry-images/checkout/invite-teammates.png';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';

import {openInviteMembersModal} from 'sentry/actionCreators/modal';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

import {SetupTaskCard, SetupTaskIllustration} from './setupTaskCard';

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
          <LinkButton
            variant="transparent"
            to={`/settings/${organization.slug}/members/`}
          >
            {t('Manage members')}
          </LinkButton>
          <Button onClick={openInvite}>{t('Add another member')}</Button>
        </Stack>
      ) : (
        <Button variant={isPrimary ? 'primary' : 'secondary'} onClick={openInvite}>
          {t('Invite Teammates')}
        </Button>
      )}
    </SetupTaskCard>
  );
}
