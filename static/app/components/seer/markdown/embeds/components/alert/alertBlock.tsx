import type {EmbedOutput} from 'sentry/components/seer/markdown/embeds/utils';

import {DetectorAlertBlock} from './alertTypes/detector';
import {IssueAlertBlock} from './alertTypes/issue';

/**
 * Dispatches on the one axis that changes how an alert is fetched and
 * rendered: whether the workflow engine models it as an automation (issue
 * alert) or a detector (metric, uptime, cron). Adding a new detector-backed
 * alert kind is a case in `detector.tsx`, not a new file here.
 */
// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function AlertBlock(props: EmbedOutput<'alert'>) {
  return props.kind === 'issue' ? (
    <IssueAlertBlock {...props} />
  ) : (
    <DetectorAlertBlock {...props} />
  );
}
