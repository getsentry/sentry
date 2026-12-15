import {WidgetType} from 'sentry/views/dashboards/types';
import type {PrebuiltDashboard} from 'sentry/views/dashboards/utils/prebuiltConfigs';
import {NEXTJS_FRONTEND_OVERVIEW_PREBUILT_CONFIG} from 'sentry/views/dashboards/utils/prebuiltConfigs/nextJsOverview/nextJsOverview';

import {NEXTJS_FRONTEND_OVERVIEW_TRACE_METRICS_PREBUILT_CONFIG} from './nextJsOverview';

const SCORE_COLUMN = 'performance_score(measurements.score.total)';

function wheelOf(config: PrebuiltDashboard) {
  return config.widgets.find(widget => widget.id === 'score-breakdown-wheel');
}

function tableOf(config: PrebuiltDashboard) {
  return config.widgets.find(widget => widget.id === 'client-transactions-table');
}

describe('NEXTJS_FRONTEND_OVERVIEW_TRACE_METRICS_PREBUILT_CONFIG', () => {
  it('keeps the spans wheel and score column in the default config', () => {
    expect(wheelOf(NEXTJS_FRONTEND_OVERVIEW_PREBUILT_CONFIG)?.widgetType).toBe(
      WidgetType.SPANS
    );
    expect(
      tableOf(NEXTJS_FRONTEND_OVERVIEW_PREBUILT_CONFIG)?.queries[0]?.fields
    ).toContain(SCORE_COLUMN);
    expect(
      tableOf(NEXTJS_FRONTEND_OVERVIEW_PREBUILT_CONFIG)?.queries[0]?.conditions
    ).toContain('ui.webvital.lcp');
  });

  it('puts the wheel on trace metrics and drops the spans score column', () => {
    const wheel = wheelOf(NEXTJS_FRONTEND_OVERVIEW_TRACE_METRICS_PREBUILT_CONFIG);
    const table = tableOf(NEXTJS_FRONTEND_OVERVIEW_TRACE_METRICS_PREBUILT_CONFIG);
    const query = table!.queries[0]!;

    expect(wheel?.widgetType).toBe(WidgetType.TRACEMETRICS);
    expect(wheel?.layout).toEqual(
      wheelOf(NEXTJS_FRONTEND_OVERVIEW_PREBUILT_CONFIG)?.layout
    );
    expect(query.fields).not.toContain(SCORE_COLUMN);
    expect(query.aggregates).not.toContain(SCORE_COLUMN);
    expect(query.conditions).not.toMatch(/ui\.webvital|ui\.interaction/);
    expect(query.fieldAliases).toHaveLength(query.fields!.length);
    expect(table?.tableWidths).toHaveLength(query.fields!.length);
  });

  it('filters trace metrics by transaction as well', () => {
    expect(
      NEXTJS_FRONTEND_OVERVIEW_TRACE_METRICS_PREBUILT_CONFIG.filters?.globalFilter?.map(
        filter => [filter.dataset, filter.tag.key]
      )
    ).toEqual([
      [WidgetType.SPANS, 'transaction'],
      [WidgetType.TRACEMETRICS, 'transaction'],
    ]);
  });
});
