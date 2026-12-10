import {AgentWriteApprovalEmbed} from 'sentry/components/seer/markdown/embeds/components/agentWriteApproval';
import {Docs} from 'sentry/components/seer/markdown/embeds/components/docs';
import {Dsn} from 'sentry/components/seer/markdown/embeds/components/dsn';
import {Issue} from 'sentry/components/seer/markdown/embeds/components/issue';
import {Profile} from 'sentry/components/seer/markdown/embeds/components/profile/profile';
import {Replay} from 'sentry/components/seer/markdown/embeds/components/replay';
import {Timestamp} from 'sentry/components/seer/markdown/embeds/components/timestamp';
import {User} from 'sentry/components/seer/markdown/embeds/components/user';
import {SeerEmbedRegistry} from 'sentry/components/seer/markdown/embeds/registry';
import {Alert} from 'sentry/views/automations/seerEmbeds/alert/alert';
import {Chart} from 'sentry/views/dashboards/seerEmbeds/chart';
import {Dashboard} from 'sentry/views/dashboards/seerEmbeds/dashboard';
import {Monitor} from 'sentry/views/detectors/seerEmbeds/monitor/monitor';
import {Conversation} from 'sentry/views/explore/seerEmbeds/conversation/conversation';
import {ConversationsQuery} from 'sentry/views/explore/seerEmbeds/conversationsQuery';
import {ErrorsQuery} from 'sentry/views/explore/seerEmbeds/errorsQuery';
import {IssuesQuery} from 'sentry/views/explore/seerEmbeds/issuesQuery';
import {Log} from 'sentry/views/explore/seerEmbeds/log/log';
import {LogsQuery} from 'sentry/views/explore/seerEmbeds/logsQuery';
import {MetricsQuery} from 'sentry/views/explore/seerEmbeds/metricsQuery';
import {Release} from 'sentry/views/explore/seerEmbeds/release';
import {ReplaysQuery} from 'sentry/views/explore/seerEmbeds/replaysQuery';
import {SavedQuery} from 'sentry/views/explore/seerEmbeds/savedQuery';
import {SpansQuery} from 'sentry/views/explore/seerEmbeds/spansQuery';
import {SeerEvent} from 'sentry/views/issueDetails/seerEmbeds/event/event';
import {SavedIssueView} from 'sentry/views/issueList/seerEmbeds/savedIssueView';
import {Trace} from 'sentry/views/performance/seerEmbeds/trace';
import {TraceWaterfall} from 'sentry/views/performance/seerEmbeds/traceWaterfall';

import {Autofix, AutofixRef} from './seerEmbeds/autofix';

const embeds = [
  AgentWriteApprovalEmbed,
  Alert,
  Autofix,
  AutofixRef,
  Chart,
  Conversation,
  ConversationsQuery,
  Dashboard,
  Docs,
  Dsn,
  ErrorsQuery,
  Issue,
  IssuesQuery,
  Log,
  LogsQuery,
  MetricsQuery,
  Monitor,
  Profile,
  Release,
  Replay,
  ReplaysQuery,
  SavedIssueView,
  SavedQuery,
  SeerEvent,
  SpansQuery,
  Timestamp,
  Trace,
  TraceWaterfall,
  User,
];
export function registerSeerEmbeds() {
  for (const embed of embeds) {
    SeerEmbedRegistry.register(embed.displayName, embed);
  }
}
