import {IconProfiling} from '@sentry/icons/profiling';

import {t} from 'sentry/locale';
import {getShortEventId} from 'sentry/utils/events';
import {generateProfileFlamechartRoute} from 'sentry/utils/profiling/routes';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  ResourceLink,
  type ResourceLinkFormatProps,
} from 'sentry/views/seer/markdown/embeds/components/resourceLink';
import type {EmbedOutput} from 'sentry/views/seer/markdown/embeds/utils';

export function ProfileLink({
  format,
  projectSlug,
  profileId,
}: EmbedOutput<'profile'> & ResourceLinkFormatProps) {
  const organization = useOrganization();
  const href = normalizeUrl(
    generateProfileFlamechartRoute({organization, projectSlug, profileId})
  );

  return (
    <ResourceLink
      format={format}
      icon={IconProfiling}
      href={href}
      title={t('Profile %s', getShortEventId(profileId))}
    />
  );
}
