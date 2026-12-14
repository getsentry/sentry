import type {CrossEvent} from 'sentry/views/explore/queryParams/crossEvent';
import type {BaseVisualize} from 'sentry/views/explore/queryParams/visualize';

/** Dataset the search agent runs against. */
export type AskSeerStrategy = 'Errors' | 'Issues' | 'Logs' | 'Metrics' | 'Traces';

/**
 * Which surface started a search agent run. Must match the `SearchAgentReferrer`
 * allowlist in `search_agent_start.py`; unknown values are ignored by the backend.
 */
export type AskSeerReferrer = 'search_bar';

export interface SeerRawResponseItem {
  end: string | null;
  group_by: string[];
  mode: string;
  query: string;
  sort: string;
  start: string | null;
  stats_period: string;
  // User-requested attributes to surface as table columns.
  extra_fields?: string[];
  // Cross-event queries; null if absent. Only applicable for explore/traces
  log_query?: string | null;
  metric_query?: string | null;
  span_query?: string | null;
  visualization?: Array<{
    chart_type?: number;
    interval?: string | null;
    transformations?: string[];
    y_axes?: string[];
  }>;
}

export interface SeerRawResponse {
  responses: SeerRawResponseItem[];
  unsupported_reason: string | null;
  // Projects Seer actually scoped the query to — a superset of the projects we
  // sent when it broadens scope. `null`/absent when there's no expansion.
  project_ids?: number[] | null;
}

export interface QueryTokensProps {
  /**
   * Cross-event (same-trace) sibling filters the agent attached to the query.
   * Drives the "Cross-event" chip and the `crossEvents` URL param applied when
   * the suggestion is chosen. Traces tab only.
   */
  crossEvents?: CrossEvent[];
  end?: string | null;
  /**
   * Projects the agent broadened the query to, when it expanded scope beyond
   * the user's selection. Set only when there is an actual expansion; drives
   * the "Projects" chip and the projects applied when the suggestion is chosen.
   */
  expandedProjectIds?: number[];
  /**
   * Extra attributes the agent wants surfaced as table columns. Drives the
   * "Fields" chip and the columns applied when the suggestion is chosen.
   */
  extraFields?: string[];
  groupBys?: string[];
  // Seer returns the interval nested per-visualization, but the chart uses a
  // single shared interval, so we hoist it to a chart-level field.
  interval?: string | null;
  query?: string;
  sort?: string;
  start?: string | null;
  statsPeriod?: string;
  unsupportedReason?: string;
  visualizations?: SeerVisualization[];
}

export type AskSeerFinalResponse<T extends QueryTokensProps> = SeerRawResponse | T;

type SeerVisualization = Pick<BaseVisualize, 'yAxes' | 'chartType' | 'transformations'>;

export interface AskSeerSearchQuery extends QueryTokensProps {
  end: string | null;
  groupBys: string[];
  mode: string;
  query: string;
  sort: string;
  start: string | null;
  statsPeriod: string;
  visualizations: SeerVisualization[];
}

/**
 * Represents a step in the search agent execution.
 */
export interface AskSeerStep {
  key: string;
}

/**
 * Response from the /search-agent/start/ endpoint.
 */
export interface AskSeerStartResponse {
  run_id: number | null;
  sentry_run_id?: string;
}

/**
 * Session data used by the polling combobox.
 */
export interface AskSeerSession<T extends QueryTokensProps = never> {
  status: 'processing' | 'completed' | 'error';
  completed_steps?: AskSeerStep[];
  current_step?: AskSeerStep | null;
  final_query?: string | null;
  final_response?: AskSeerFinalResponse<T> | null;
  unsupported_reason?: string | null;
}

/**
 * Full response from the /search-agent/state/ endpoint.
 */
export interface AskSeerPollingResponse<T extends QueryTokensProps> {
  session: AskSeerSession<T> | null;
}
