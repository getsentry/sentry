import {
  createElement,
  lazy,
  Suspense,
  useContext,
  useLayoutEffect,
  useState,
} from 'react';

import type {SeerEmbedComponent, SeerEmbedProps} from './registry';
import {SeerEmbedLoadedContext, SeerEmbedRegistry} from './registry';
import type {SeerEmbedName} from './schemas';

const loaders: Record<SeerEmbedName, () => Promise<SeerEmbedComponent>> = {
  agentWriteApproval: () =>
    import('./components/agentWriteApproval').then(m => m.AgentWriteApprovalEmbed),
  alert: () => import('./components/alert/alert').then(m => m.Alert),
  autofix: () => import('./components/autofix').then(m => m.Autofix),
  autofixRef: () => import('./components/autofix').then(m => m.AutofixRef),
  chart: () => import('./components/chart').then(m => m.Chart),
  conversation: () =>
    import('./components/conversation/conversation').then(m => m.Conversation),
  conversationsQuery: () =>
    import('./components/conversationsQuery').then(m => m.ConversationsQuery),
  dashboard: () => import('./components/dashboard').then(m => m.Dashboard),
  docs: () => import('./components/docs').then(m => m.Docs),
  dsn: () => import('./components/dsn').then(m => m.Dsn),
  errorsQuery: () => import('./components/errorsQuery').then(m => m.ErrorsQuery),
  event: () => import('./components/event/event').then(m => m.SeerEvent),
  issue: () => import('./components/issue').then(m => m.Issue),
  issuesQuery: () => import('./components/issuesQuery').then(m => m.IssuesQuery),
  log: () => import('./components/log/log').then(m => m.Log),
  logsQuery: () => import('./components/logsQuery').then(m => m.LogsQuery),
  metricsQuery: () => import('./components/metricsQuery').then(m => m.MetricsQuery),
  monitor: () => import('./components/monitor/monitor').then(m => m.Monitor),
  profile: () => import('./components/profile/profile').then(m => m.Profile),
  pullRequestDiff: () =>
    import('./components/pullRequestDiff/pullRequestDiff').then(m => m.PullRequestDiff),
  release: () => import('./components/release').then(m => m.Release),
  replay: () => import('./components/replay').then(m => m.Replay),
  replaysQuery: () => import('./components/replaysQuery').then(m => m.ReplaysQuery),
  savedIssueView: () => import('./components/savedIssueView').then(m => m.SavedIssueView),
  savedQuery: () => import('./components/savedQuery').then(m => m.SavedQuery),
  spansQuery: () => import('./components/spansQuery').then(m => m.SpansQuery),
  timestamp: () => import('./components/timestamp').then(m => m.Timestamp),
  trace: () => import('./components/trace').then(m => m.Trace),
  traceWaterfall: () => import('./components/traceWaterfall').then(m => m.TraceWaterfall),
  user: () => import('./components/user').then(m => m.User),
};

function EmbedLoaded() {
  const onLoad = useContext(SeerEmbedLoadedContext);
  useLayoutEffect(() => onLoad?.(), [onLoad]);
  return null;
}

function FailedEmbed({fallback = null}: SeerEmbedProps) {
  return fallback;
}

function lazyEmbed(load: () => Promise<SeerEmbedComponent>) {
  let component: SeerEmbedComponent | undefined;
  let loading: Promise<SeerEmbedComponent> | undefined;

  function preload() {
    loading ??= load()
      .catch(() => FailedEmbed)
      .then(loaded => (component = loaded));
    return loading;
  }

  const Lazy = lazy(() => preload().then(loaded => ({default: loaded})));

  function LazySeerEmbed(props: SeerEmbedProps) {
    // Fixed at mount: swapping `Lazy` for the loaded component later would remount the embed.
    const [Embed] = useState(() => component ?? Lazy);
    return createElement(
      Suspense,
      {fallback: null},
      createElement(Embed, props),
      createElement(EmbedLoaded)
    );
  }

  return {component: LazySeerEmbed, preload};
}

const lazyEmbeds = Object.entries(loaders).map(([name, load]) => ({
  name,
  ...lazyEmbed(load),
}));

for (const {name, component} of lazyEmbeds) {
  SeerEmbedRegistry.register(name, component);
}

/** @internal used in tests */
export function preloadSeerEmbeds() {
  return Promise.all(lazyEmbeds.map(({preload}) => preload()));
}

export {SeerEmbedRegistry} from './registry';
