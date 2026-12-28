export type TelemetryKind =
  | 'session'
  | 'span'
  | 'log'
  | 'metric'
  | 'error'
  | 'classifier'
  | 'enrichment'
  | 'other';

export interface TelemetryItem {
  attributes: Record<string, unknown> | null;
  itemId: string;
  kind: TelemetryKind;
  projectId: number;
  /**
   * A few readable fields per kind, without the `sentry.` prefix:
   * - session: `session.status`, `session.errors`, `session.sequence`, `session.end_reason`
   * - span: `op`, `description`, `transaction`, `status`, `duration_ms`, `gen_ai.*`
   * - log: `body`, `severity_text`
   * - metric: `metric_name`, `metric_type`, `value`
   * - error: `title`, `level`, `group_id`, `culprit`, `transaction`
   * - classifier: `classifier.name`, `.label`, `.matched`, `.probability`,
   *   `.threshold`, `.polarity`, `.model`, `.evidence` (JSON), `.span_id`,
   *   `gen_ai.conversation.id`
   */
  summary: Record<string, unknown>;
  timestamp: string;
  traceId: string;
}

export interface SessionTelemetry {
  conversationIds: string[];
  counts: Partial<Record<TelemetryKind, number>>;
  issueIds: number[];
  items: TelemetryItem[];
  replayIds: string[];
  sessionId: string;
  traceIds: string[];
  truncated: boolean;
}
