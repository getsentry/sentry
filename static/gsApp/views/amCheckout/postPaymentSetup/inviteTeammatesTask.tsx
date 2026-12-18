import inviteTeammatesIllustration from 'sentry-images/checkout/invite-teammates.png';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';

import {openInviteMembersModal} from 'sentry/actionCreators/modal';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {SetupTaskCard, SetupTaskIllustration} from './setupTaskCard';

const ILLUSTRATION_PLACEMENT = {
  width: '434px',
  height: '191px',
  top: '4px',
  left: '-49px',
  cssTransform: 'scaleX(-1) rotate(20.18deg)',
} as const;

interface InviteTeammatesTaskProps {
  hasInvited: boolean;
  onInvitesSent: () => void;
}

export function InviteTeammatesTask({
  hasInvited,
  onInvitesSent,
}: InviteTeammatesTaskProps) {
  const organization = useOrganization();
  const openInvite = () =>
    openInviteMembersModal({source: 'post_payment_setup', onInvitesSent});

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
      {hasInvited ? (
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
        <Button variant="primary" onClick={openInvite}>
          {t('Invite Teammates')}
        </Button>
      )}
    </SetupTaskCard>
  );
}
