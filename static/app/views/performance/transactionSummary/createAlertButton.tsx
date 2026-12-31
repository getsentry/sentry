import {IconSiren} from '@sentry/icons/siren';

import type {LinkButtonProps} from '@sentry/scraps/button';
import {LinkButton} from '@sentry/scraps/button';
import {Link} from '@sentry/scraps/link';

import {t, tct} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import type {EventView} from 'sentry/utils/discover/eventView';
import {useProjects} from 'sentry/utils/useProjects';
import {
  canCreateAlerts,
  getCreateAlertFromViewUrl,
} from 'sentry/views/alerts/createAlertFromView';
import type {MetricAlertType} from 'sentry/views/alerts/wizard/options';

type CreateAlertFromViewButtonProps = Omit<LinkButtonProps, 'aria-label' | 'to'> & {
  /**
   * Discover query used to create the alert
   */
  eventView: EventView;
  organization: Organization;
  projects: Project[];
  alertType?: MetricAlertType;
  className?: string;

  /**
   * Called when the user is redirected to the alert builder
   */
  onClick?: () => void;
  referrer?: string;
};

export function CreateAlertFromViewButton({
  projects,
  eventView,
  organization,
  referrer,
  onClick,
  alertType,
  ...buttonProps
}: CreateAlertFromViewButtonProps) {
  const {projects: allProjects} = useProjects();
  const canCreateAlert = canCreateAlerts(organization, allProjects);
  const to = getCreateAlertFromViewUrl({
    projects,
    eventView,
    organization,
    referrer,
    alertType,
  });

  const permissionTooltipText = tct(
    'Ask your organization owner or manager to [settingsLink:enable alerts access] for you.',
    {settingsLink: <Link to={`/settings/${organization.slug}/`} />}
  );

  return (
    <LinkButton
      aria-label={t('Create Monitor')}
      disabled={!canCreateAlert}
      onClick={() => onClick?.()}
      icon={<IconSiren />}
      to={to}
      tooltipProps={{
        'aria-label': t('Alert permissions'),
        title: canCreateAlert ? undefined : permissionTooltipText,
        position: 'top',
        maxWidth: 270,
      }}
      {...buttonProps}
    >
      {buttonProps.children ?? t('Create Monitor')}
    </LinkButton>
  );
}
