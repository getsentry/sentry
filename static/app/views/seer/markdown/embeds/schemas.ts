import {z} from 'zod';

import {API_ACCESS_SCOPES} from 'sentry/constants/apiAccessScopes';

const isoTimestampSchema = z.iso.datetime({offset: true});

// Sentry URLs carry page filter times with no offset (`start=2026-09-11T10:02:00`)
// and every consumer reads them as UTC, so the agent copies that form back.
const pageFilterTimestampSchema = z.iso.datetime({offset: true, local: true});

const chartPointSchema = z.object({
  x: z.union([z.string(), z.number()]),
  y: z
    .number()
    .nullable()
    .describe('Value at x, or null when there is no data. Never use 0 for missing data.'),
  filled: z
    .boolean()
    .optional()
    .describe('Whether a fill transformation produced this value'),
  smoothed: z
    .boolean()
    .optional()
    .describe('Whether a smoothing transformation produced this value'),
});

const chartSeriesDataSchema = z.array(chartPointSchema).min(1).max(200);

const chartSeriesSchema = z.union([
  z.object({
    label: z.string().describe('Legend label for the series'),
    data: chartSeriesDataSchema,
  }),
  z.object({
    name: z.string().describe('Legacy alias for label'),
    data: chartSeriesDataSchema,
  }),
]);

// Agents often emit bare numbers for IDs; keep as a plain union (no .transform)
// so gen:embed-widgets can still export JSON Schema.
const idString = z.union([z.string(), z.number()]);

/**
 * Page filters shared by every query embed. Seer supplies these separately from
 * the search string so the frontend can hand them to the canonical URL builders
 * rather than parsing them back out of a pre-built querystring.
 */
const pageFilterFields = {
  projects: z
    .array(idString)
    .optional()
    .describe('Project IDs. Omit for the "My Projects" selection.'),
  environments: z.array(z.string()).optional(),
  statsPeriod: z
    .string()
    .regex(/^\d+[smhdw]$/)
    .optional()
    .describe(
      'Relative time range, e.g. "24h" or "7d". Mutually exclusive with start/end.'
    ),
  start: pageFilterTimestampSchema.optional(),
  end: pageFilterTimestampSchema.optional(),
};

const exploreQueryFields = {
  ...pageFilterFields,
  query: z.string().default(''),
  mode: z.enum(['samples', 'aggregate']).default('samples'),
  groupBy: z.array(z.string()).optional(),
  yAxes: z
    .array(z.string())
    .optional()
    .describe('Aggregate functions to chart, e.g. "count()" or "p95(span.duration)".'),
  transformations: z
    .array(z.array(z.string().min(1)))
    .optional()
    .describe(
      'Ordered transformations indexed by yAxes, including duplicate axes. Use [] for a raw axis. ' +
        'Steps use events-timeseries syntax, e.g. [[], ["fill(locf)", "smooth(sma,3)"]]. ' +
        'With no yAxes, transformations apply to the default aggregate.'
    ),
  interval: z
    .string()
    .regex(/^[1-9]\d*[smhdw]$/)
    .optional()
    .describe('Bucket interval shared by all axes, e.g. "5m" or "1h".'),
  sort: z.string().optional(),
  fields: z.array(z.string()).optional(),
  title: z.string().min(1).optional(),
};

const exploreQuerySchema = z
  .object(exploreQueryFields)
  .refine(data => (data.transformations?.length ?? 0) <= (data.yAxes?.length || 1), {
    path: ['transformations'],
    message: 'Each transformation array must correspond to a y-axis.',
  });

type SeerEmbedLevel = 'inline' | 'block';

export interface SeerEmbedExample {
  data: Record<string, unknown>;
  label: string;
  level?: SeerEmbedLevel;
}

interface SeerEmbedSchema {
  description: string;
  level: SeerEmbedLevel[];
  schema: z.ZodObject;
  examples?: SeerEmbedExample[];
  /**
   * Org feature(s) the widget is offered behind. Gates generation only: it
   * reaches Python through `embed_widgets.generated.json` and decides which
   * widgets the agent is told it may emit. Rendering never reads it, so an
   * embed already present in a conversation renders whether or not the org
   * holds the flag.
   *
   * A list is satisfied by any one of its flags — an entitlement spread across
   * several plan flags is granted by whichever one the org's plan carries.
   */
  featureFlag?: string | string[];
}

/**
 * Autofix is a Seer plan entitlement. Seat-based, legacy usage-based and
 * token-billed plans each grant it under their own flag.
 */
const SEER_PLAN_AUTOFIX_FEATURES = [
  'organizations:seat-based-seer-enabled',
  'organizations:seer-added',
  'organizations:token-billed-seer-enabled',
];

export const SEER_EMBED_SCHEMAS = {
  timestamp: {
    description:
      'Display a formatted timestamp inline. ALL datetime values MUST use this embed — never output a bare date/time or relative phrase (e.g. "two days ago") as plaintext. Use format "absolute" for a specific date/time and "relative" for a human-friendly relative duration (the UI renders it live). Do not include redundant plaintext alongside the embed.',
    level: ['inline'],
    schema: z.object({
      value: z.string(),
      format: z.enum(['absolute', 'relative']).default('absolute'),
    }),
    examples: [
      {label: 'Absolute', data: {value: '2025-07-15T14:30:00Z', format: 'absolute'}},
      {label: 'Relative', data: {value: '2025-07-15T14:30:00Z', format: 'relative'}},
    ],
  },
  docs: {
    description:
      'Link to a page in the Sentry documentation (docs.sentry.io only). ' +
      'The href MUST be an absolute https://docs.sentry.io/... URL. ' +
      'NEVER use this for Sentry issue links — use `issue` or `issuesQuery` instead.',
    level: ['inline'],
    schema: z.object({href: z.string(), title: z.string()}),
    examples: [
      {
        label: 'Doc link',
        data: {href: 'https://docs.sentry.io/product/issues/', title: 'Issues'},
      },
    ],
  },
  dashboard: {
    description:
      'The ONLY way to reference a saved Sentry dashboard. ' +
      'Use the dashboard ID exactly as returned by the dashboard API. ' +
      'Include the API-provided title when available. ' +
      'Inline: renders a compact link. ' +
      'Block: renders a live preview of the dashboard widgets. Do not duplicate ' +
      'the widget titles, queries, visualizations, or values as text. ' +
      'Never use a markdown link for dashboard references.',
    level: ['inline', 'block'],
    schema: z.object({id: idString, title: z.string().min(1).optional()}),
    examples: [{label: 'Dashboard', data: {id: '123', title: 'Application health'}}],
  },
  dsn: {
    description:
      'Display a copyable Sentry DSN (Data Source Name) string. ' +
      'Use this whenever presenting a DSN to the user — never output it as bare text.',
    level: ['block'],
    schema: z.object({value: z.string()}),
    examples: [
      {label: 'DSN', data: {value: 'https://examplePublicKey@o0.ingest.sentry.io/0'}},
    ],
  },
  user: {
    description:
      'Mention a Sentry user or team inline. Renders an avatar and display name. ' +
      'Use the actor type ("user" or "team") and the actor\'s ID and name.',
    level: ['inline'],
    schema: z.object({id: z.string(), type: z.enum(['user', 'team']), name: z.string()}),
    examples: [
      {label: 'User', data: {id: '1', type: 'user', name: 'Jane Doe'}},
      {label: 'Team', data: {id: '2', type: 'team', name: 'platform'}},
    ],
  },
  issue: {
    description:
      'The ONLY way to reference a Sentry issue. ' +
      'An issue has two ids, and each has its own field: `id` takes only the ' +
      'numeric group ID (e.g. "7716642857") and `shortId` takes only the short ID ' +
      '(e.g. "JAVASCRIPT-22SP"). Pass both when you have both. Copy each from the ' +
      'field of the same name in a tool result, and never write an id you have ' +
      'not seen there: when you have only one of them, pass that one alone and ' +
      'omit the other. Never put one kind of id in the other field. ' +
      'Inline: renders a compact link with the short id. ' +
      'Block: renders a full interactive issue row with title, events, ' +
      'assignee, and trend graph — do NOT duplicate any of that data as text. ' +
      'When referencing 2+ issues, use one `issuesQuery` listing their short IDs, ' +
      'e.g. `issue:[JAVASCRIPT-22SP,JAVASCRIPT-39HX]`. ' +
      'Never use `docs` or markdown links for issue references.',
    level: ['inline', 'block'],
    // The agent is told to keep the two ids apart, but older conversations and
    // Seer's investigation summaries put a short ID in `id`, or the group ID in
    // `shortId`, and those still have to render. So the shapes are not enforced.
    // An embed with neither id still parses, so the embed can show its own
    // error for it instead of rendering nothing. `seerEmbedsToJsonSchemas`
    // requires one of the two, but only Seer's `embed()` and the notebook writer
    // check against it: tags the agent writes straight into a reply reach this
    // reader unchecked. Loose, so a body with neither id keeps the keys it did
    // send, and the embed's report can show how the agent named them.
    schema: z.looseObject({
      id: idString
        .optional()
        .describe(
          'The numeric group ID, copied from the `id` field of a tool result ' +
            '(e.g. "7716642857"). Digits only: never a short ID. Omit it when ' +
            "no tool result has shown you this issue's group ID."
        ),
      shortId: z
        .string()
        .min(1)
        .optional()
        .describe(
          'The short ID, copied from the `shortId` field of a tool result ' +
            '(e.g. "JAVASCRIPT-22SP"): a project slug, a hyphen, and a short ' +
            'alphanumeric suffix. Never a numeric ID. Omit it when no tool ' +
            "result has shown you this issue's short ID."
        ),
    }),
    examples: [
      {
        label: 'Inline',
        level: 'inline',
        data: {id: '7716642857', shortId: 'JAVASCRIPT-22SP'},
      },
      {
        label: 'Block',
        level: 'block',
        data: {id: '7716642857', shortId: 'JAVASCRIPT-22SP'},
      },
    ],
  },
  replay: {
    description:
      'The ONLY way to reference a Sentry Session Replay. ' +
      'Use the replay ID, not the legacy project-slug:replay-id form. ' +
      'Provide eventTimestamp as an ISO 8601 timestamp with a timezone offset ' +
      '(for example, Z or +00:00) when the replay should open around a relevant event. ' +
      'Inline: renders a compact link. ' +
      'Block: renders a standalone replay reference. ' +
      'Never use a markdown link for replay references.',
    level: ['inline', 'block'],
    schema: z.object({
      id: z.string().min(1),
      eventTimestamp: isoTimestampSchema
        .describe('ISO 8601 timestamp with a timezone offset (for example, Z or +00:00)')
        .optional(),
    }),
    examples: [
      {
        label: 'Inline',
        level: 'inline',
        data: {id: '4c1f2e3d1234567890', eventTimestamp: '2026-08-25T16:37:12Z'},
      },
      {
        label: 'Block',
        level: 'block',
        data: {id: '4c1f2e3d1234567890', eventTimestamp: '2026-08-25T16:37:12Z'},
      },
    ],
  },
  release: {
    description:
      'The ONLY way to reference a Sentry release. ' +
      'Use `version` exactly as the releases API returns it. ' +
      'Provide `projectId` when the release belongs to a specific project. ' +
      'Inline: renders a compact link. ' +
      'Block: renders release metadata, new issues, commit authors, the last commit, ' +
      'and recent deploys. Do not duplicate that data as text. ' +
      'Never use a markdown link for release references.',
    level: ['inline', 'block'],
    schema: z.object({version: z.string().min(1), projectId: idString.optional()}),
    examples: [{label: 'Release', data: {version: 'example-app@1.2.3', projectId: '1'}}],
  },
  pullRequestDiff: {
    description:
      'The ONLY way to show the diff of a pull request: never write it in a code block. ' +
      'Use it whenever the user asks to see the diff or the changes of a pull request. ' +
      'Renders every changed file with line numbers. The browser loads the diff from ' +
      'the source provider, so do not fetch it just to show it. It shows in full even ' +
      'when you could only read a part of it. Do not repeat the diff as text. ' +
      '`repo` is the full repository name, such as "owner/name". ' +
      '`url` is the web URL of the pull request. Set it when you know it. ' +
      'For a single commit or a change you suggest, write a `diff` code block instead.',
    level: ['block'],
    schema: z.object({
      repo: z.string().min(1),
      number: idString,
      url: z.string().min(1).optional(),
    }),
    examples: [
      {
        label: 'Pull request',
        data: {
          repo: 'example-org/example-repo',
          number: 123,
          url: 'https://github.com/example-org/example-repo/pull/123',
        },
      },
    ],
  },
  chart: {
    description:
      'Display numeric data as a compact Sentry-style chart. For line, area, and bar charts, ' +
      'prefer at least three points. Use x_axis "time" with ISO 8601 timestamps; ' +
      'timestamps without an offset are read as UTC. Category axes always render as bars. ' +
      'Duration values are milliseconds, percentage values are 0-100, and byte values are raw bytes. ' +
      'Use y null for a bucket with no data and copy a null value as null; never write 0 for ' +
      'missing data. A count of 0 is data, so keep it as 0. When values come from a transformed ' +
      "time series, copy each row's filled and smoothed flags onto its point (comparisonFilled and " +
      'comparisonSmoothed for a comparison series) so the chart tooltip can say they were derived ' +
      'rather than observed.',
    level: ['block'],
    schema: z
      .object({
        title: z.string().min(1),
        subtitle: z.string().optional(),
        visualization: z.enum(['line', 'area', 'bar']).default('line'),
        x_axis: z.enum(['time', 'category']).default('time'),
        y_axis_unit: z
          .enum(['number', 'percentage', 'duration', 'bytes'])
          .default('number'),
        series: z.array(chartSeriesSchema).min(1).max(5),
      })
      .superRefine((chart, context) => {
        if (chart.x_axis === 'time') {
          chart.series.forEach((series, seriesIndex) => {
            series.data.forEach((point, pointIndex) => {
              if (
                typeof point.x !== 'string' ||
                !pageFilterTimestampSchema.safeParse(point.x).success
              ) {
                context.addIssue({
                  code: 'custom',
                  message: 'Time-axis values must be ISO 8601 timestamps',
                  path: ['series', seriesIndex, 'data', pointIndex, 'x'],
                });
              }
            });
          });
        }
      }),
    examples: [
      {
        label: 'Error volume',
        data: {
          title: 'Error volume',
          subtitle: 'Last 6 hours',
          visualization: 'area',
          x_axis: 'time',
          y_axis_unit: 'number',
          series: [
            {
              label: 'Errors',
              data: [
                {x: '2026-07-30T12:00:00Z', y: 12},
                {x: '2026-07-30T13:00:00Z', y: 18},
                {x: '2026-07-30T14:00:00Z', y: 15},
                {x: '2026-07-30T15:00:00Z', y: 31},
                {x: '2026-07-30T16:00:00Z', y: 46},
                {x: '2026-07-30T17:00:00Z', y: 38},
              ],
            },
          ],
        },
      },
      {
        label: 'Gaps and filled values',
        data: {
          title: 'p95 latency',
          subtitle: 'Linear fill; the latest bucket has no data yet',
          visualization: 'line',
          x_axis: 'time',
          y_axis_unit: 'duration',
          series: [
            {
              label: 'p95(span.duration)',
              data: [
                {x: '2026-07-30T12:00:00Z', y: 120},
                {x: '2026-07-30T13:00:00Z', y: 135, filled: true},
                {x: '2026-07-30T14:00:00Z', y: 150},
                {x: '2026-07-30T15:00:00Z', y: 142},
                {x: '2026-07-30T16:00:00Z', y: null},
              ],
            },
          ],
        },
      },
    ],
  },
  autofix: {
    featureFlag: SEER_PLAN_AUTOFIX_FEATURES,
    description:
      'Render one step of a Seer Autofix run (root cause, solution, or code ' +
      'changes) as a collapsible block linking back to the issue. ' +
      'Emit this embed whenever the user signals intent to fix, solve, ' +
      'debug, or resolve a problem — e.g. "fix this issue", "solve the ' +
      'problem", "find the root cause", "why is this happening", "how do I ' +
      'resolve this error" — or asks for the status/result of an autofix ' +
      'run already in progress. `id` and `shortId` are the issue the run ' +
      'belongs to, exactly as the issue API returns them. `step` is the ' +
      'autofix step identifier exactly as the autofix API reports it — the ' +
      'UI renders the human-readable label, so do not send a display ' +
      'string. `result` is the markdown summary for that step. Send the ' +
      "step's detail in the structured fields rather than folding it into " +
      '`result`, so it renders as the same sections a live run shows: ' +
      '`fiveWhys` and `reproductionSteps` for `root_cause`, `steps` for ' +
      '`solution`. Prefer this embed over a plaintext explanation whenever ' +
      'an issue can be autofixed, and emit one embed per step rather than ' +
      'combining multiple steps into one.',
    level: ['block'],
    schema: z.object({
      step: z.enum(['root_cause', 'solution', 'code_changes', 'pr_iteration']),
      result: z.string(),
      id: z.string(),
      shortId: z.string(),
      fiveWhys: z
        .array(z.string())
        .optional()
        .describe('root_cause only: the causal chain, most immediate cause first.'),
      reproductionSteps: z
        .array(z.string())
        .optional()
        .describe('root_cause only: ordered steps that reproduce the error.'),
      steps: z
        .array(z.object({title: z.string(), description: z.string()}))
        .optional()
        .describe(
          'solution only: ordered steps to resolve the issue. Each element MUST be an object with "title" (string) and "description" (string) — never a plain string.'
        ),
    }),
    examples: [
      {
        label: 'Root cause',
        data: {
          id: '1234567890',
          shortId: 'EXMPL-123',
          result:
            '`CartService.total()` reduces the line items without an initial ' +
            'accumulator, so an empty cart throws instead of totalling to zero.',
          fiveWhys: [
            '`POST /checkout` returned a 500 for every request with an empty cart.',
            '`CartService.total()` threw `TypeError: Reduce of empty array with no initial value`.',
            '`items.reduce((sum, item) => sum + item.price)` was called without a second argument.',
            'With no initial value `reduce` uses the first element as the seed, which an empty array does not have.',
            'The empty cart path was never covered — every test seeded at least one line item.',
          ],
          reproductionSteps: [
            'Sign in and add a single item to the cart.',
            'Remove that item, leaving the cart empty.',
            'Open `/checkout`, which calls `POST /api/checkout/quote`.',
            'The request 500s and the page renders the generic error state.',
          ],
          step: 'root_cause' as const,
        },
      },
      {
        label: 'Plan',
        data: {
          id: '1234567890',
          shortId: 'EXMPL-123',
          result:
            'Seed the reduction with `0` so an empty cart totals to zero, and cover the path with a test.',
          steps: [
            {
              title: 'Pass an initial accumulator to `CartService.total()`',
              description:
                'Change `items.reduce((sum, item) => sum + item.price)` to pass `0` as the second argument.',
            },
            {
              title: 'Add a regression test for the empty cart',
              description:
                'Assert `total()` returns `0` for `[]` in `src/checkout/cartService.test.ts`.',
            },
          ],
          step: 'solution' as const,
        },
      },
    ],
  },
  alert: {
    description:
      'The ONLY way to reference a Sentry Alert. ' +
      'Monitors decide when data becomes an issue; an Alert is the rule that runs ' +
      'actions (email, Slack, tickets, webhooks) when issues from its projects or ' +
      'connected Monitors match its triggers and filters. ' +
      "Use the Alert's id from the workflows API (`/workflows/`, " +
      'get_organization_workflow / list_organization_workflows) with `kind` ' +
      '"issue". This holds for every Alert, including one connected to a metric, ' +
      'cron, or uptime Monitor. ' +
      'Reference the Monitor itself with the `monitor` embed, never with this one. ' +
      'Include the API-provided name when available. ' +
      'Inline: renders a compact link. ' +
      "Block: renders the Alert's settings, conditions, and actions. " +
      'Do not duplicate those details as text. ' +
      'Never use a markdown link for alert references.',
    level: ['inline', 'block'],
    schema: z.object({
      id: z.string().min(1),
      kind: z
        .enum(['metric', 'issue', 'uptime', 'cron'])
        .describe(
          'Always "issue" for an Alert. "metric", "uptime", and "cron" are legacy ' +
            'values that expect a Monitor (detector) id; do not use them.'
        ),
      name: z.string().min(1).optional(),
    }),
    examples: [
      {
        label: 'Alert',
        data: {id: '881', kind: 'issue', name: 'New checkout issues to #checkout'},
      },
      {
        label: 'Alert connected to a metric Monitor',
        data: {id: '6120', kind: 'issue', name: 'High error rate email'},
      },
    ],
  },
  monitor: {
    description:
      'The ONLY way to reference a Sentry Monitor. ' +
      'A Monitor decides when data becomes an issue: a metric, cron, uptime, or ' +
      "mobile builds Monitor, or a project's default Error or Issue Stream Monitor. " +
      'Use the numeric id from the detectors API (`/detectors/`, ' +
      'get_organization_detector / list_organization_detectors). ' +
      'Do NOT use the GUID `id` from the Crons API (`/monitors/`, ' +
      'list_organization_monitors); look up the cron Monitor in the detectors API ' +
      'instead. ' +
      'To reference an Alert that acts on issues from a Monitor, use the `alert` ' +
      'embed. ' +
      'Include the API-provided name when available. ' +
      'Inline: renders a compact link. ' +
      'Block: loads the live Monitor and renders its type-specific configuration. ' +
      'Never use a markdown link for monitor references.',
    level: ['inline', 'block'],
    schema: z.object({id: z.string().min(1), name: z.string().min(1).optional()}),
    examples: [{label: 'Monitor', data: {id: '9931', name: 'nightly-billing-sync'}}],
  },
  savedIssueView: {
    description:
      'The ONLY way to reference a saved Sentry issue view. ' +
      'Use the view ID exactly as the issue-views API returns it. ' +
      'Include the API-provided name when available. ' +
      'Inline: renders a compact link. ' +
      'Block: loads the saved filters and renders a live preview of matching issues. ' +
      'Do not duplicate the issue titles, event counts, priorities, or assignees as text. ' +
      'Never use a markdown link for issue view references.',
    level: ['inline', 'block'],
    schema: z.object({id: z.string().min(1), name: z.string().min(1).optional()}),
    examples: [
      {label: 'Saved issue view', data: {id: '77', name: 'Unresolved in checkout'}},
    ],
  },
  savedQuery: {
    description:
      'The ONLY way to reference a saved Explore query. ' +
      'Use the saved query ID exactly as the API returns it and set `dataset` ' +
      'to the dataset it was saved against. ' +
      'Include the API-provided name when available. ' +
      'Never use a markdown link for saved query references. ' +
      'Inline renders a link; block fetches the saved query and shows its ' +
      "name, filter, group-by and visualize, linking to the query's own " +
      'parameters rather than just its id.',
    level: ['inline', 'block'],
    schema: z.object({
      id: z.string().min(1),
      // Every value the saved query API can report, not just the four Explore
      // surfaces. `segment_spans` and `ai_conversations` are what the API
      // returns for a good share of real saved queries, and an embed whose
      // props fail to parse renders nothing at all.
      dataset: z.enum([
        'spans',
        'segment_spans',
        'logs',
        'metrics',
        'replays',
        'ai_conversations',
      ]),
      name: z.string().min(1).optional(),
    }),
    examples: [
      {
        label: 'Saved query',
        data: {id: '312', dataset: 'spans', name: 'Slow checkout spans'},
      },
    ],
  },
  trace: {
    description:
      'The ONLY way to reference a Sentry trace. Renders a compact link. ' +
      'Use the 32-character trace ID. Provide `timestamp` when known so the ' +
      'link opens on the right time range, and `spanId` to focus a span. ' +
      'This never renders the waterfall itself — when the user wants to see the ' +
      'trace, emit the separate `traceWaterfall` embed. ' +
      'Never use a markdown link for trace references.',
    level: ['inline'],
    schema: z.object({
      traceId: z.string().min(1),
      timestamp: isoTimestampSchema.optional(),
      spanId: z.string().min(1).optional(),
    }),
    examples: [
      {
        label: 'Trace',
        data: {
          traceId: 'a1b2c3d4e5f678901234567890abcdef',
          timestamp: '2026-08-25T16:37:12Z',
        },
      },
    ],
  },
  traceWaterfall: {
    description:
      'Render the live, interactive trace waterfall for one trace. ' +
      'This is a large, data-heavy widget that loads the whole span tree, so only ' +
      'emit it when the user actually wants to look at the trace — they asked to ' +
      'see it, or the answer is about the shape or timing of the spans. Merely ' +
      'citing a trace is the `trace` embed, which does NOT expand into a waterfall. ' +
      'Use the 32-character trace ID. Provide `timestamp` when known so the ' +
      'waterfall opens on the right time range, and `spanId` to focus a span. ' +
      'Do not duplicate the waterfall spans or duration details as text. ' +
      'Emit at most one per response.',
    level: ['block'],
    schema: z.object({
      traceId: z.string().min(1),
      timestamp: isoTimestampSchema.optional(),
      spanId: z.string().min(1).optional(),
    }),
    examples: [
      {
        label: 'Trace waterfall',
        data: {
          traceId: 'a1b2c3d4e5f678901234567890abcdef',
          timestamp: '2026-08-25T16:37:12Z',
        },
      },
    ],
  },
  profile: {
    description:
      'The ONLY way to reference a Sentry profile (the flamegraph view). ' +
      'Requires both the profile ID and the slug of the project it belongs to. ' +
      'Inline: renders a compact link with the short profile id. ' +
      'Block: renders a preview with the transaction, duration, thread count, ' +
      'environment, release, OS, device, received time, and a flamechart — ' +
      'do NOT duplicate any of that data as text. ' +
      'Never use a markdown link for profile references.',
    level: ['inline', 'block'],
    schema: z.object({projectSlug: z.string().min(1), profileId: z.string().min(1)}),
    examples: [
      {
        label: 'Inline',
        level: 'inline',
        data: {projectSlug: 'javascript', profileId: '7f3c2b1a9d8e4f60'},
      },
      {
        label: 'Block',
        level: 'block',
        data: {projectSlug: 'javascript', profileId: '7f3c2b1a9d8e4f60'},
      },
    ],
  },
  event: {
    description:
      'The ONLY way to reference a single error event inside a Sentry issue. ' +
      '`id` is the 32-character event ID and `issueId` is the numeric group ID ' +
      'the event belongs to, both exactly as the events API returns them. ' +
      'Include the issue short ID as `shortId` when available. ' +
      'When referencing the issue as a whole rather than one of its events, use ' +
      'the `issue` embed instead. ' +
      'Inline: renders a compact link to the event. ' +
      'Block: renders the event with its title, message, culprit, and context — ' +
      'do NOT duplicate any of that as text. ' +
      'Set `view` to "tags" to also render the full tag list for the event, or ' +
      'to "tag" together with `tagKeys` to render how those tags are distributed ' +
      'across the issue -- pass every key the user asked about in one embed ' +
      'rather than repeating the embed per key, and keep it to a handful. ' +
      'Leave `view` as "summary" unless the user asked about tags. ' +
      'Never use a markdown link for event references.',
    level: ['inline', 'block'],
    schema: z.object({
      id: z.string().min(1),
      issueId: z.string().min(1),
      shortId: z.string().min(1).optional(),
      view: z.enum(['summary', 'tags', 'tag']).default('summary'),
      // Deliberately uncapped: a `.max()` would make an over-long list fail to
      // parse, and an embed whose props fail to parse renders nothing at all.
      // The block caps how many it draws instead.
      tagKeys: z
        .array(z.string().min(1))
        .optional()
        .describe(
          'Required when view is "tag". The tag keys to break down, e.g. ["browser", "os"].'
        ),
    }),
    examples: [
      {
        label: 'Event',
        data: {
          id: '8f2c1a9d7e6b4f30a1b2c3d4e5f60718',
          issueId: '5551212',
          shortId: 'JAVASCRIPT-22SP',
        },
      },
      {
        label: 'All tags',
        level: 'block',
        data: {
          id: '8f2c1a9d7e6b4f30a1b2c3d4e5f60718',
          issueId: '5551212',
          shortId: 'JAVASCRIPT-22SP',
          view: 'tags',
        },
      },
      {
        label: 'Single tag breakdown',
        level: 'block',
        data: {
          id: '8f2c1a9d7e6b4f30a1b2c3d4e5f60718',
          issueId: '5551212',
          shortId: 'JAVASCRIPT-22SP',
          view: 'tag',
          tagKeys: ['browser'],
        },
      },
      {
        label: 'Several tag breakdowns',
        level: 'block',
        data: {
          id: '8f2c1a9d7e6b4f30a1b2c3d4e5f60718',
          issueId: '5551212',
          shortId: 'JAVASCRIPT-22SP',
          view: 'tag',
          tagKeys: ['browser', 'os', 'release'],
        },
      },
    ],
  },
  log: {
    description:
      'The ONLY way to reference a single log line (Explore > Logs). ' +
      '`id` is the log item ID exactly as the logs API returns it. Provide ' +
      '`traceId`, `projectId`, and `timestamp` whenever the API gave them to ' +
      'you — without them the embed has to scan a wider window to find the row. ' +
      'When referencing a SET of logs defined by a search, use the `logsQuery` ' +
      'embed instead. ' +
      'Inline: renders a compact link that opens the log row in Explore. ' +
      'Block: renders the log row with its message, severity, and timestamp — ' +
      'do NOT duplicate any of that as text. ' +
      'Set `view` to "attributes" to also render the full attribute list for the ' +
      'log, or to "attribute" together with `attribute` to break that one ' +
      'attribute down across matching logs. Leave `view` as "summary" unless the ' +
      'user asked about attributes. ' +
      'Never use a markdown link for log references.',
    level: ['inline', 'block'],
    schema: z.object({
      id: z.string().min(1),
      traceId: z.string().min(1).optional(),
      projectId: idString.optional(),
      timestamp: isoTimestampSchema.optional(),
      view: z.enum(['summary', 'attributes', 'attribute']).default('summary'),
      attribute: z
        .string()
        .min(1)
        .optional()
        .describe(
          'Required when view is "attribute". The attribute key to break down, e.g. "severity".'
        ),
    }),
    examples: [
      {
        label: 'Inline',
        level: 'inline',
        data: {
          id: '019bfe1c-4c1f-7e3d-9a2f-3e6b1a2c3d4e',
          traceId: 'a1b2c3d4e5f678901234567890abcdef',
          projectId: '1',
          timestamp: '2026-08-25T16:37:12Z',
        },
      },
      {
        label: 'Block',
        level: 'block',
        data: {
          id: '019bfe1c-4c1f-7e3d-9a2f-3e6b1a2c3d4e',
          traceId: 'a1b2c3d4e5f678901234567890abcdef',
          projectId: '1',
          timestamp: '2026-08-25T16:37:12Z',
        },
      },
      {
        label: 'All attributes',
        level: 'block',
        data: {
          id: '019bfe1c-4c1f-7e3d-9a2f-3e6b1a2c3d4e',
          traceId: 'a1b2c3d4e5f678901234567890abcdef',
          projectId: '1',
          timestamp: '2026-08-25T16:37:12Z',
          view: 'attributes',
        },
      },
      {
        label: 'Single attribute breakdown',
        level: 'block',
        data: {
          id: '019bfe1c-4c1f-7e3d-9a2f-3e6b1a2c3d4e',
          traceId: 'a1b2c3d4e5f678901234567890abcdef',
          projectId: '1',
          timestamp: '2026-08-25T16:37:12Z',
          view: 'attribute',
          attribute: 'severity',
        },
      },
    ],
  },
  issuesQuery: {
    description:
      'The ONLY way to list multiple Sentry issues. Takes issue search syntax, which ' +
      'has no OR, AND, or parentheses: space-separated terms are always ANDed. ' +
      'To match any of several values, use list syntax on one key: ' +
      '`level:[error,fatal]`. ' +
      'To list several specific issues, or issues that match different text, put ' +
      'their short IDs in ONE `issue:` filter: ' +
      '`issue:[JAVASCRIPT-22SP,JAVASCRIPT-39HX]`. Never repeat the `issue:` filter — ' +
      'an issue has a single short ID, so ' +
      '`issue:JAVASCRIPT-22SP issue:JAVASCRIPT-39HX` matches nothing. ' +
      'The `issue:` filter only accepts short IDs — to search by numeric group ID, ' +
      'use `issue.id:[7716642857,7716642858]` instead. ' +
      'Inline renders a link; block renders the first five matching issues with ' +
      'title, trend graph, events, priority, and assignee. ' +
      'Do NOT duplicate those issues as text or a markdown table. ' +
      'Use the singular `issue` embed only when referencing one known issue.',
    level: ['inline', 'block'],
    schema: z.object({
      ...pageFilterFields,
      query: z.string().default(''),
      sort: z.string().optional(),
      title: z.string().min(1).optional(),
    }),
    examples: [
      {
        label: 'Unresolved errors',
        data: {
          query: 'is:unresolved level:error',
          statsPeriod: '7d',
          title: 'Unresolved errors',
        },
      },
      {
        label: 'Specific issues',
        level: 'block',
        data: {
          query: 'issue:[JAVASCRIPT-22SP,JAVASCRIPT-39HX,JAVASCRIPT-39ZF]',
          title: 'Related issues',
        },
      },
    ],
  },
  errorsQuery: {
    description:
      'Preview an errors (Discover) query. ' +
      'Use mode "samples" to show individual error events and "aggregate" to ' +
      'group and chart them. ' +
      '`query` uses event search syntax. In samples mode `fields` are ' +
      'non-aggregate table columns; in aggregate mode `fields` must include the ' +
      'group-by columns and at least one aggregate function, such as "count()" ' +
      'or "count_unique(user)". ' +
      'Inline renders a link; block renders the first five matching rows beneath ' +
      'a timeseries chart of the total across the period — the chart is never ' +
      'broken out per group. When aggregate mode names only aggregates and no ' +
      'group-by columns, the chart replaces the table. Provide `yAxes` to pick ' +
      'which aggregate is charted; samples mode charts the event count. ' +
      'The block already lists those rows and charts them, so do NOT repeat ' +
      'them as a markdown table or restate their values as text.',
    level: ['inline', 'block'],
    schema: z.object({
      ...pageFilterFields,
      query: z.string().default(''),
      mode: z.enum(['samples', 'aggregate']).default('samples'),
      fields: z.array(z.string()).optional(),
      yAxes: z.array(z.string()).optional(),
      sort: z.string().optional(),
      title: z.string().min(1).optional(),
    }),
    examples: [
      {
        label: 'Recent errors',
        data: {
          query: 'event.type:error',
          mode: 'samples',
          fields: ['title', 'project', 'user.display', 'timestamp'],
          statsPeriod: '24h',
          title: 'Recent errors',
        },
      },
      {
        label: 'Errors by title',
        data: {
          query: '',
          mode: 'aggregate',
          fields: ['title', 'project', 'count_unique(user)'],
          sort: '-count_unique_user',
          statsPeriod: '1h',
          yAxes: ['count()'],
          title: 'Errors by title',
        },
      },
      {
        // No group-by columns, so there is only ever one row to show and the
        // chart stands in for the table.
        label: 'Total errors',
        data: {
          query: 'event.type:error',
          mode: 'aggregate',
          fields: ['count()'],
          statsPeriod: '24h',
          title: 'Total errors',
        },
      },
    ],
  },
  spansQuery: {
    description:
      'Preview an Explore > Traces (spans) query. ' +
      'Use mode "samples" for individual spans and mode "aggregate" for grouped ' +
      'results, supplying `groupBy` and `yAxes`. ' +
      '`query` uses span search syntax, e.g. "span.op:http.client". ' +
      'Inline renders a link; block renders the first five matching rows beneath ' +
      'a timeseries chart of the same query. A query with `groupBy` charts the ' +
      'top five groups as one series each, matching the rows below it; every ' +
      'other query charts a single total for the period. Provide `yAxes` to pick ' +
      'which aggregate is charted — samples mode, and any query naming none, ' +
      'charts "count(span.duration)". When aggregate mode supplies no `groupBy` ' +
      'there is only one row to show, so the chart replaces the table. ' +
      'The block already lists those rows and charts them, so do NOT repeat ' +
      'them as a markdown table or restate their values as text.',
    level: ['inline', 'block'],
    schema: exploreQuerySchema,
    examples: [
      {
        label: 'Slow HTTP spans',
        data: {
          query: 'span.op:http.client',
          mode: 'samples',
          fields: ['span.description', 'span.op', 'span.duration', 'timestamp'],
          sort: '-span.duration',
          statsPeriod: '24h',
          title: 'Slow HTTP spans',
        },
      },
      {
        label: 'p95 by span op',
        data: {
          query: '',
          mode: 'aggregate',
          groupBy: ['span.op'],
          yAxes: ['p95(span.duration)'],
          sort: '-p95_span_duration',
          statsPeriod: '7d',
          title: 'p95 by span op',
        },
      },
      {
        // No group-by columns, so there is only ever one row to show and the
        // chart stands in for the table.
        label: 'Total spans',
        data: {
          query: 'span.op:http.client',
          mode: 'aggregate',
          yAxes: ['count(span.duration)'],
          statsPeriod: '24h',
          title: 'Total spans',
        },
      },
    ],
  },
  logsQuery: {
    description:
      'Preview an Explore > Logs query. ' +
      'Use mode "samples" to show individual log rows and "aggregate" to group ' +
      'and chart them. In aggregate mode supply `groupBy` and `yAxes`. ' +
      '`query` uses log search syntax, e.g. "severity:error". ' +
      'Inline renders a link; block renders the first five matching rows ' +
      'beneath a timeseries — one series per group when grouped, log volume ' +
      'otherwise. An aggregate that groups by nothing collapses to a single ' +
      'row, so there the chart replaces the table. ' +
      'The block already lists those rows and charts them, so do NOT repeat ' +
      'them as a markdown table or restate their values as text.',
    level: ['inline', 'block'],
    schema: exploreQuerySchema,
    examples: [
      {
        label: 'Error logs',
        data: {query: 'severity:error', mode: 'samples', statsPeriod: '24h'},
      },
      {
        label: 'Log volume by severity',
        data: {
          query: '',
          mode: 'aggregate',
          groupBy: ['severity'],
          yAxes: ['count(message)'],
          statsPeriod: '7d',
        },
      },
    ],
  },
  conversation: {
    description:
      'The ONLY way to reference a single AI agent conversation (Explore > Agents). ' +
      'Use the `conversationId` exactly as the agents conversations API returns it. ' +
      'Include the API-provided `title` when available, and `start`/`end` (the ' +
      "conversation's own first and last span timestamps) so the embed can scope " +
      'its query instead of scanning the default window. ' +
      'Inline: renders a compact link. ' +
      'Block: renders the conversation transcript with its LLM call, token, cost, ' +
      'and tool totals. Do not duplicate the messages or those totals as text. ' +
      'Never use a markdown link for conversation references.',
    level: ['inline', 'block'],
    schema: z.object({
      id: z.string().min(1),
      title: z.string().min(1).optional(),
      projects: z.array(idString).optional(),
      start: isoTimestampSchema.optional(),
      end: isoTimestampSchema.optional(),
    }),
    examples: [
      {
        label: 'Conversation',
        data: {
          id: '4821',
          title: 'Refund request escalated to a human',
          start: '2026-08-25T16:37:12Z',
          end: '2026-08-25T16:39:02Z',
        },
      },
    ],
  },
  conversationsQuery: {
    description:
      'Preview the AI agent conversations list (Explore > Agents) filtered by a ' +
      'search query. Use this when pointing the user at a SET of conversations — ' +
      'if you have a specific conversation ID, use the `conversation` embed instead. ' +
      '`query` uses span search syntax over gen_ai spans, e.g. ' +
      '"gen_ai.request.model:gpt-4o". Negation is not supported. ' +
      'Use `agents` to filter to specific agent names. ' +
      'Inline renders a link; block renders the first five matching conversations ' +
      'with their duration, message count, errors and cost — do NOT repeat ' +
      'those rows as a markdown table or restate their values as text.',
    level: ['inline', 'block'],
    schema: z.object({
      ...pageFilterFields,
      query: z.string().default(''),
      agents: z
        .array(z.string())
        .optional()
        .describe('Filter to these agent names, as reported by gen_ai.agent.name.'),
      title: z.string().min(1).optional(),
    }),
    examples: [
      {
        label: 'Conversations with tool errors',
        data: {
          query: 'gen_ai.tool.name:*',
          statsPeriod: '24h',
          title: 'Conversations using tools',
        },
      },
    ],
  },
  replaysQuery: {
    description:
      'Preview the Session Replay list filtered by a search query. ' +
      'Use this when pointing the user at a SET of replays — if you have a ' +
      'specific replay ID, use the `replay` embed instead. ' +
      '`query` uses replay search syntax, e.g. "user.email:user@example.com". ' +
      'Inline renders a link; block renders the first five matching replays ' +
      'with their platform, duration, error count and activity — do NOT repeat ' +
      'those rows as a markdown table or restate their values as text.',
    level: ['inline', 'block'],
    schema: z.object({
      ...pageFilterFields,
      query: z.string().default(''),
      sort: z.string().optional(),
      title: z.string().min(1).optional(),
    }),
    examples: [
      {
        label: 'Replays with rage clicks',
        data: {query: 'count_rage_clicks:>0', statsPeriod: '7d'},
      },
    ],
  },
  metricsQuery: {
    description:
      'Preview an Explore > Metrics query for a single trace metric. ' +
      'Requires the metric `name` and `type` exactly as the metrics API returns ' +
      'them. Use mode "aggregate" with `groupBy`/`yAxes` to chart the metric, or ' +
      '"samples" to list raw points. ' +
      'Name `yAxes` the short way, e.g. "p95(value)" — the embed qualifies them ' +
      'with the metric itself. Omit `yAxes` to use the default aggregate for the ' +
      "metric's type. " +
      'Inline renders a link; block renders a timeseries chart with the first ' +
      'five matching rows beneath it. An aggregate that groups by nothing ' +
      'collapses to a single row, so there the chart replaces the table. ' +
      'The block already lists those rows and charts them, so do NOT repeat ' +
      'them as a markdown table or restate their values as text.',
    level: ['inline', 'block'],
    schema: exploreQuerySchema.safeExtend({
      name: z.string().min(1),
      type: z.string().min(1),
      unit: z.string().min(1).nullish(),
    }),
    examples: [
      {
        label: 'Checkout latency metric',
        data: {
          name: 'checkout.latency',
          type: 'distribution',
          unit: 'millisecond',
          mode: 'aggregate',
          yAxes: ['p95(value)'],
          statsPeriod: '24h',
        },
      },
    ],
  },
  autofixRef: {
    featureFlag: SEER_PLAN_AUTOFIX_FEATURES,
    description:
      'Render a live view of one Seer Autofix step (root cause, solution, code ' +
      'changes, or PR iteration) that fetches and updates itself in the browser. ' +
      'Emit this immediately after starting or continuing an autofix step via RPC, in ' +
      'place of polling for the result yourself and writing it up: the embed ' +
      'shows progress while the step runs, then the result once it completes, ' +
      'with buttons to continue to the next step or retry on error. `id` and ' +
      '`shortId` are the issue the run belongs to, exactly as the issue API ' +
      'returns them. `runId` is the run identifier returned by the RPC call ' +
      '(its `sentry_run_id`, or `run_id` if that is unavailable). `step` is the ' +
      'autofix step identifier exactly as the autofix API reports it — the UI ' +
      'renders the human-readable label, so do not send a display string.',
    level: ['block'],
    schema: z.object({
      step: z.enum(['root_cause', 'solution', 'code_changes', 'pr_iteration']),
      id: z.string(),
      shortId: z.string(),
      runId: z.union([z.string(), z.number()]),
    }),
    examples: [
      {
        label: 'Root cause',
        data: {
          id: '1234567890',
          shortId: 'EXMPL-123',
          runId: '018f2c1a-6b7e-7c3e-9a2f-3e6b1a2c3d4e',
          step: 'root_cause' as const,
        },
      },
    ],
  },
} as const satisfies Record<string, SeerEmbedSchema>;

export const mcpWriteSchema = z.object({
  server: z.string().min(1),
  tool: z.string().min(1),
  arguments: z.record(z.string(), z.unknown()),
});

export const STRUCTURED_SEER_EMBED_SCHEMAS = {
  agentWriteApproval: {
    description: 'Request approval for Sentry API write scopes or a single MCP call.',
    level: ['block'],
    schema: z
      .object({
        inputId: z.string().uuid(),
        requiredScopes: z.array(z.enum(API_ACCESS_SCOPES)),
        mcp: mcpWriteSchema.optional(),
        sessionId: z.string().min(1),
        status: z.enum(['pending', 'approved', 'rejected']),
      })
      .refine(data =>
        data.mcp ? !data.requiredScopes.length : data.requiredScopes.length > 0
      ),
  },
} as const satisfies Record<string, SeerEmbedSchema>;

export const ALL_SEER_EMBED_SCHEMAS = {
  ...SEER_EMBED_SCHEMAS,
  ...STRUCTURED_SEER_EMBED_SCHEMAS,
};

export type SeerEmbedName = keyof typeof ALL_SEER_EMBED_SCHEMAS;

export function seerEmbedsToJsonSchemas(): Array<{
  body: Record<string, unknown>;
  description: string;
  level: SeerEmbedLevel[];
  name: string;
  examples?: Array<{data: Record<string, unknown>; label: string}>;
  featureFlag?: string | string[];
}> {
  return Object.entries(SEER_EMBED_SCHEMAS).map(([name, entry]) => {
    const def: SeerEmbedSchema = entry;
    const body = z.toJSONSchema(def.schema, {io: 'input'});
    if (name === 'chart') {
      // superRefine is not exported. Apply its rules to new generation without
      // changing the reader used by historical conversations.
      body.allOf = [
        {
          if: {properties: {x_axis: {const: 'category'}}, required: ['x_axis']},
          then: {
            properties: {visualization: {const: 'bar'}},
            required: ['visualization'],
          },
          else: {
            properties: {
              series: {
                items: {
                  properties: {
                    data: {
                      items: {
                        properties: {
                          x: z.toJSONSchema(isoTimestampSchema, {io: 'input'}),
                        },
                      },
                    },
                  },
                },
              },
            },
          },
        },
      ];
    }
    if (name === 'issue') {
      // Either id alone is enough, but not neither. The reader still parses a
      // body with neither, so older conversations render; only Seer's
      // `embed()` and the notebook writer, which validate against this, reject it.
      body.anyOf = [{required: ['id']}, {required: ['shortId']}];
      // The reader is loose only so its missing-id report keeps the keys it
      // got. With `anyOf` set, Seer prints this body to the agent as raw JSON
      // schema, so don't tell the agent that extra keys are welcome.
      delete body.additionalProperties;
    }
    return {
      name,
      description: def.description,
      level: [...def.level],
      body,
      ...(def.examples && {
        examples: def.examples.map(e => ({label: e.label, data: e.data})),
      }),
      ...(def.featureFlag !== undefined && {featureFlag: def.featureFlag}),
    };
  });
}
