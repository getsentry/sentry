export const enum SectionKey {
  /**
   * Trace timeline or linked error
   */
  TRACE = 'trace',

  USER_FEEDBACK = 'user-feedback',
  SEER = 'seer',
  EXTERNAL_ISSUES = 'external-issues',
  PEOPLE = 'people',
  ACTIVITY = 'activity',

  UPTIME = 'uptime', // Only Uptime issues
  ASSERTIONS = 'assertions', // Only Uptime issues
  DOWNTIME = 'downtime',
  CRON_TIMELINE = 'cron-timeline', // Only Cron issues
  HIGHLIGHTS = 'highlights',
  RESOURCES = 'resources', // Position controlled by flag

  EXCEPTION = 'exception',
  GPU_CRASH_REPORT = 'gpu-crash-report',
  STACKTRACE = 'stacktrace',
  CHAINED_EXCEPTION = 'chained-exception',
  THREADS = 'threads',
  SPANS = 'spans',
  EVIDENCE = 'evidence',
  MESSAGE = 'message',

  SUSPECT_ROOT_CAUSE = 'suspect-root-cause',

  SPAN_EVIDENCE = 'span-evidence',
  HYDRATION_DIFF = 'hydration-diff',
  REPLAY = 'replay',

  CSP = 'csp',
  TEMPLATE = 'template',

  BREADCRUMBS = 'breadcrumbs',
  LOGS = 'logs',
  METRICS = 'metrics',
  SPAN_ATTRIBUTES = 'span-attributes',
  /**
   * Also called images loaded
   */
  DEBUGMETA = 'debugmeta',
  PROGUARD = 'proguard',
  REQUEST = 'request',

  TAGS = 'tags',
  SCREENSHOT = 'screenshot',
  FEATURE_FLAGS = 'feature-flags',

  CONTEXTS = 'contexts',
  EXTRA = 'extra',
  PACKAGES = 'packages',
  VIEW_HIERARCHY = 'view-hierarchy',
  FLAMEGRAPH_ATTACHMENT = 'flamegraph-attachment',
  ATTACHMENTS = 'attachments',
  SDK = 'sdk',
  GROUPING_INFO = 'grouping-info',
  PROCESSING_ERROR = 'processing-error',
  CONFIGURATION_PROBLEM = 'configuration-problem',
  CONFIGURATION_TROUBLESHOOTING = 'configuration-troubleshooting',
  RRWEB = 'rrweb', // Legacy integration prior to replays

  MERGED_ISSUES = 'merged',
  SIMILAR_ISSUES = 'similar',

  REGRESSION_SUMMARY = 'regression-summary',
  REGRESSION_BREAKPOINT_CHART = 'regression-breakpoint-chart',
  REGRESSION_FLAMEGRAPH = 'regression-flamegraph',
  REGRESSION_PROFILE_COMPARISON = 'regression-profile-comparison',
  REGRESSION_EVENT_COMPARISON = 'regression-event-comparison',
  REGRESSION_POTENTIAL_CAUSES = 'regression-potential-causes',
  REGRESSION_AFFECTED_TRANSACTIONS = 'regression-affected-transactions',

  AI_INPUT = 'ai-input',
  AI_OUTPUT = 'ai-output',

  MCP_INPUT = 'mcp-input',
  MCP_OUTPUT = 'mcp-output',

  SPAN_LINKS = 'span-links',

  INSIGHT_DIFF = 'insight-diff',
  XRAY_DIFF = 'xray-diff',

  PROFILE_PREVIEW = 'profile-preview',
  STACKTRACE_FLAMEGRAPH = 'stacktrace-flamegraph',
}

export type FoldSectionKey = SectionKey | string;
