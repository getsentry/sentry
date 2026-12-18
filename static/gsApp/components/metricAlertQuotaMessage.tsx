import {IconWarning} from '@sentry/icons/warning';

import {Button} from '@sentry/scraps/button';
import {Link} from '@sentry/scraps/link';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t, tct} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {makeMonitorBasePathname} from 'sentry/views/detectors/pathnames';

import {openUpsellModal} from 'getsentry/actionCreators/modal';
import {useMetricDetectorLimit} from 'getsentry/overrides/useMetricDetectorLimit';

function UpgradeLink({children}: {children?: React.ReactNode}) {
  const organization = useOrganization();

  return (
    <Button
      variant="link"
      onClick={() => {
        openUpsellModal({organization, source: 'metric-alert-quota'});
      }}
    >
      {children}
    </Button>
  );
}

export function MetricAlertQuotaIcon() {
  const metricAlertQuota = useMetricDetectorLimit();
  const organization = useOrganization();

  if (metricAlertQuota?.hasReachedLimit) {
    return (
      <Tooltip
        aria-label={t('Monitor quota')}
        title={tct(
          "You have reached your plan's limit on metric monitors. [removeLink:Disable or remove existing monitors] or [upgradeLink:upgrade your plan].",
          {
            removeLink: <Link to={makeMonitorBasePathname(organization.slug)} />,
            upgradeLink: <UpgradeLink />,
          }
        )}
      >
        <IconWarning variant="muted" size="sm" />
      </Tooltip>
    );
  }

  return null;
}

export function MetricAlertQuotaMessage() {
  const organization = useOrganization();
  const metricAlertQuota = useMetricDetectorLimit();

  if (metricAlertQuota?.hasReachedLimit) {
    return tct(
      "You have reached your plan's limit on metric monitors ([limit]). [removeLink:Disable or remove existing monitors] or [upgradeLink:upgrade your plan].",
      {
        limit: metricAlertQuota.detectorLimit.toLocaleString(),
        removeLink: <Link to={makeMonitorBasePathname(organization.slug)} />,
        upgradeLink: <UpgradeLink />,
      }
    );
  }

  if (metricAlertQuota?.detectorLimit === metricAlertQuota.detectorCount + 1) {
    return tct(
      'You have used [count] of [limit] metric monitors for your plan. To increase the limit, [upgradeLink:upgrade your plan].',
      {
        count: metricAlertQuota.detectorCount.toLocaleString(),
        limit: metricAlertQuota.detectorLimit.toLocaleString(),
        upgradeLink: <UpgradeLink />,
      }
    );
  }

  return null;
}
