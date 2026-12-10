import {
  ResourceLink,
  type ResourceLinkFormatProps,
} from 'sentry/components/seer/markdown/embeds/components/resourceLink';
import {SEER_EMBED_ICONS} from 'sentry/components/seer/markdown/embeds/embedIcons';
import type {EmbedOutput} from 'sentry/components/seer/markdown/embeds/utils';
import {t} from 'sentry/locale';
import {makeAutomationDetailsPathname} from 'sentry/utils/url/automationPathnames';
import {useOrganization} from 'sentry/utils/useOrganization';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';

export function AlertLink({
  format,
  id,
  kind,
  name,
}: EmbedOutput<'alert'> & ResourceLinkFormatProps) {
  const organization = useOrganization();

  // Under the workflow engine an issue alert is an automation, while metric,
  // uptime and cron alerts are all detectors.
  const href =
    kind === 'issue'
      ? makeAutomationDetailsPathname(organization.slug, id)
      : makeMonitorDetailsPathname(organization.slug, id);

  return (
    <ResourceLink
      format={format}
      icon={SEER_EMBED_ICONS.alert}
      href={href}
      title={name ?? t('Alert %s', id)}
    />
  );
}
