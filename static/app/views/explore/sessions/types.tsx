export type SessionStatus =
  | 'ok'
  | 'exited'
  | 'errored'
  | 'crashed'
  | 'abnormal'
  | 'unhandled';

export interface SessionUser {
  email: string | null;
  id: string | null;
  username: string | null;
}

/**
 * A classifier's verdict about one of a session's conversations. Verdicts are
 * rows of the session (`classifier.<attribute>`), so they are searchable as
 * `classifier.user_frustrated:true` and `has:classifier.*`.
 */
export interface SessionVerdict {
  /**
   * The classifier's result attribute, e.g. `user_frustrated`.
   */
  attribute: string;
  conversationId: string | null;
  /**
   * What the verdict is about: a message excerpt, the failed tool calls, or the
   * conversation as a whole (Seer's binary models give no excerpt).
   */
  evidence: VerdictEvidence | null;
  label: string;
  matched: boolean;
  /**
   * `local-rules` for local development's rule-based stand-ins, `seer` for
   * Seer's models.
   */
  model: string | null;
  /**
   * `positive` for good news (praise); a negative match marks the session.
   */
  polarity: 'negative' | 'positive' | string;
  probability: number | null;
  /**
   * The span the verdict is about, where it goes in the session's timeline.
   */
  spanId: string | null;
  threshold: number | null;
  timestamp: string | null;
  traceId: string | null;
}

export type VerdictEvidence =
  | {excerpt: string; kind: 'message'; role: string}
  | {
      calls: Array<{spanId: string; status: string; tool: string}>;
      kind: 'tool_calls';
      total: number;
    }
  | {kind: 'conversation'};

export interface SessionRow {
  browserName: string | null;
  conversationIds: string[];
  country: string | null;
  duration: number | null;
  endReason: string | null;
  environment: string | null;
  errorEventCount: number;
  errors: number;
  flags: Record<string, string>;
  healthy: boolean;
  issueIds: number[];
  lastSeenAt: string;
  lifecycle: string | null;
  markers: string[];
  mcpClientName: string | null;
  mcpClientVersion: string | null;
  mcpSessionId: string | null;
  osName: string | null;
  parentId: string | null;
  projectId: number;
  release: string | null;
  replayId: string | null;
  sdkName: string | null;
  sessionId: string;
  startedAt: string;
  status: SessionStatus;
  user: SessionUser | null;
  /**
   * The classifiers' verdicts about its conversations, newest first.
   */
  classifiers?: SessionVerdict[];
}

/**
 * A session from `/organizations/{org}/sessions-v2/live/`.
 */
export interface LiveSessionRow extends SessionRow {
  /**
   * Whether it had an error in the live window.
   */
  erroringNow: boolean;
  /**
   * Its newest update.
   */
  lastActivityAt: string;
}

export interface LiveBreakdownRow {
  erroring: number;
  /**
   * Releases only: when the release was first seen.
   */
  firstSeen: string | null;
  sessions: number;
  value: string | null;
}

export interface LiveSessions {
  activeSessions: number;
  activeUsers: number;
  breakdowns: {
    environment: LiveBreakdownRow[];
    project: LiveBreakdownRow[];
    release: LiveBreakdownRow[];
  };
  erroringSessions: number;
  now: string;
  recentCrashCount: number;
  recentCrashes: LiveSessionRow[];
  /**
   * Active sessions per minute over the last hour, as [unix seconds, count].
   */
  series: Array<[number, number]>;
  sessions: LiveSessionRow[];
  truncated: boolean;
  windowMinutes: number;
}

export type HealthMarkerKind = 'session' | 'conversation';

export interface HealthMarker {
  createdBy: {id: string; name: string} | null;
  dateCreated: string | null;
  /**
   * The platform defaults have string ids (`crashed`, `anr`, …), saved markers
   * a number as a string.
   */
  id: string;
  isDefault: boolean;
  kind: HealthMarkerKind;
  name: string;
  projectId: number | null;
  query: string;
  /**
   * Classifier markers only: what decides their verdicts, `seer` or
   * `local-rules`.
   */
  model?: string;
  /**
   * `classifier` for an enabled classifier's marker (`classifier:<attribute>`),
   * which can't be edited.
   */
  source?: 'default' | 'saved' | 'classifier';
}

export type HealthMarkerPayload = Pick<
  HealthMarker,
  'name' | 'query' | 'kind' | 'projectId'
>;

/**
 * An issue of the session regression detector, from
 * `/organizations/{org}/sessions-v2/regressions/`.
 */
export interface SessionRegression {
  firstSeen: string;
  id: string;
  lastSeen: string;
  /**
   * When the issue was open, to place it on the chart.
   */
  openPeriods: Array<{end: string | null; start: string}>;
  priority: number | null;
  projectId: number;
  release: string | null;
  shortId: string;
  /**
   * The cohort that drives it: `flags.new_checkout=true × browser.name=Safari`.
   */
  split: Array<{key: string; value: string}>;
  status: 'ongoing' | 'resolved';
  subtitle: string;
  /**
   * What regressed: a marker, a classifier, or `Session volume`.
   */
  title: string;
}
