import type {ComponentType} from 'react';
import {IconClock} from '@sentry/icons/clock';
import {IconGlobe} from '@sentry/icons/globe';
import {IconGraph} from '@sentry/icons/graph';
import {IconIssues} from '@sentry/icons/issues';
import {IconMobile} from '@sentry/icons/mobile';
import type {SVGIconProps} from '@sentry/icons/svgIcon';
import {IconTimer} from '@sentry/icons/timer';
import * as Sentry from '@sentry/react';
import {useQuery} from '@tanstack/react-query';

import {Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {unreachable} from 'sentry/utils/unreachable';
import {useOrganization} from 'sentry/utils/useOrganization';
import {describeFlagGuardrailDetector} from 'sentry/views/detectors/components/forms/flagGuardrail/flagGuardrailFormData';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';
import {EnabledStatusIndicator} from 'sentry/views/seer/markdown/embeds/components/enabledStatusIndicator';
import {SeerEmbedBlock} from 'sentry/views/seer/markdown/embeds/components/seerEmbedBlock';
import {SEER_EMBED_ICONS} from 'sentry/views/seer/markdown/embeds/embedIcons';
import type {EmbedOutput} from 'sentry/views/seer/markdown/embeds/utils';

import {CronMonitor} from './monitorTypes/cron';
import {ErrorMonitor} from './monitorTypes/error';
import {MetricMonitor} from './monitorTypes/metric';
import {MobileBuildMonitor} from './monitorTypes/mobileBuild';
import {SessionHealthMonitor} from './monitorTypes/sessionHealth';
import {UptimeMonitor} from './monitorTypes/uptime';

const MONITOR_TYPE_ICONS: Record<Detector['type'], ComponentType<SVGIconProps>> = {
  error: IconIssues,
  metric_issue: IconGraph,
  monitor_check_in_failure: IconClock,
  uptime_domain_failure: IconGlobe,
  preprod_size_analysis: IconMobile,
  session_health: IconGraph,
  flag_rollout_guardrail: IconGraph,
  issue_stream: IconTimer,
};

function monitorDetailsApiOptions(organizationSlug: string, detectorId: string) {
  return apiOptions.as<Detector>()(
    '/organizations/$organizationIdOrSlug/detectors/$detectorId/',
    {path: {organizationIdOrSlug: organizationSlug, detectorId}, staleTime: 30_000}
  );
}

/**
 * `unreachable` only guards this at compile time -- if the API ever returns a
 * detector type this union doesn't know about yet, the switch below would
 * otherwise fail silently. Report it once per type per page load.
 */
const reportedUnknownMonitorTypes = new Set<string>();

function reportUnknownMonitorType(type: string) {
  if (process.env.NODE_ENV === 'development') {
    // eslint-disable-next-line no-console
    console.warn(`[Monitor] unknown detector type: ${type}`);
    return;
  }

  if (reportedUnknownMonitorTypes.has(type)) {
    return;
  }
  reportedUnknownMonitorTypes.add(type);

  Sentry.withScope(scope => {
    scope.setLevel('warning');
    scope.setTag('monitor.detector_type', type);
    scope.setFingerprint(['seer-monitor-unknown-detector-type', type]);
    Sentry.captureException(new Error(`[Monitor] unknown detector type: ${type}`));
  });
}

/**
 * Dispatches to the one component that knows how to preview this monitor type.
 * Adding a monitor type is a new file under `monitorTypes/`, plus a case here
 * and an icon above -- keep the type-specific rendering out of this file.
 */
function MonitorBlockContent({
  detector,
  organization,
}: {
  detector: Detector;
  organization: Organization;
}) {
  switch (detector.type) {
    case 'error':
      return <ErrorMonitor detector={detector} organization={organization} />;
    case 'metric_issue':
      return <MetricMonitor detector={detector} />;
    case 'monitor_check_in_failure':
      return <CronMonitor detector={detector} />;
    case 'uptime_domain_failure':
      return <UptimeMonitor detector={detector} />;
    case 'preprod_size_analysis':
      return <MobileBuildMonitor detector={detector} />;
    case 'session_health':
      return <SessionHealthMonitor detector={detector} />;
    case 'flag_rollout_guardrail':
      return <Text>{describeFlagGuardrailDetector(detector)}</Text>;
    case 'issue_stream':
      // Project monitors have no per-detector config to preview.
      return null;
    default: {
      const unhandled = unreachable(detector);
      reportUnknownMonitorType((unhandled as Detector).type);
      return <Text variant="danger">{t('Unsupported monitor type.')}</Text>;
    }
  }
}

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function MonitorBlock({id, name}: EmbedOutput<'monitor'>) {
  const organization = useOrganization();
  const href = makeMonitorDetailsPathname(organization.slug, id);
  const {
    data: detector,
    isError,
    isPending,
  } = useQuery({...monitorDetailsApiOptions(organization.slug, id), retry: false});
  const icon = detector
    ? (MONITOR_TYPE_ICONS[detector.type] ?? SEER_EMBED_ICONS.monitor)
    : SEER_EMBED_ICONS.monitor;

  return (
    <SeerEmbedBlock
      href={href}
      icon={icon}
      linkLabel={t('View Monitor')}
      status={detector ? <EnabledStatusIndicator enabled={detector.enabled} /> : null}
      testId="seer-monitor-embed"
      title={detector?.name ?? name ?? t('Monitor %s', id)}
    >
      {isPending ? (
        <LoadingIndicator />
      ) : isError || !detector ? (
        <Text variant="danger">{t('Unable to load monitor details.')}</Text>
      ) : (
        <MonitorBlockContent detector={detector} organization={organization} />
      )}
    </SeerEmbedBlock>
  );
}
