import {
  ResourceLink,
  type ResourceLinkFormatProps,
} from 'sentry/components/seer/markdown/embeds/components/resourceLink';
import {SEER_EMBED_ICONS} from 'sentry/components/seer/markdown/embeds/embedIcons';
import type {EmbedOutput} from 'sentry/components/seer/markdown/embeds/utils';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';

export function MonitorLink({
  format,
  id,
  name,
}: EmbedOutput<'monitor'> & ResourceLinkFormatProps) {
  const organization = useOrganization();
  const href = makeMonitorDetailsPathname(organization.slug, id);

  return (
    <ResourceLink
      format={format}
      icon={SEER_EMBED_ICONS.monitor}
      href={href}
      title={name ?? t('Monitor %s', id)}
    />
  );
}
