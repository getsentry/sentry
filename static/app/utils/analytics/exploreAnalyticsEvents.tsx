import type {Organization} from 'sentry/types/organization';
import type {TraceItemDataset} from 'sentry/types/traceItem';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';

export type TransformationAnalyticsSource = 'explore' | 'dashboards';

type TransformationAnalyticsContext = {
  organization: Organization;
  source: TransformationAnalyticsSource;
  traceItemDataset:
    | TraceItemDataset.SPANS
    | TraceItemDataset.LOGS
    | TraceItemDataset.TRACEMETRICS;
  transformation_index: number;
};

type TransformationType = 'fill' | 'smooth';

export type DroppedDataAnalyticsSource = 'explore' | 'discover' | 'dashboards';

type DroppedDataAnalyticsContext = {
  dataset: DiscoverDatasets;
  organization: Organization;
  source: DroppedDataAnalyticsSource;
};

export type ExploreAnalyticsEventParameters = {
  'explore.chart_context.annotation_chart_clicked': DroppedDataAnalyticsContext & {
    annotation_count: number;
    categories: string[];
    element: 'chip' | 'marker';
  };
  'explore.chart_context.annotation_page_changed': DroppedDataAnalyticsContext & {
    direction: 'next' | 'previous';
    focused: boolean;
    page: number;
  };
  'explore.chart_context.annotation_release_clicked': DroppedDataAnalyticsContext & {
    focused: boolean;
    page: number;
  };
  'explore.chart_context.annotation_sort_changed': DroppedDataAnalyticsContext & {
    direction: string;
    sort: string;
  };
  'explore.chart_context.annotation_types_changed': DroppedDataAnalyticsContext & {
    categories: string[];
  };
  'explore.chart_context.drawer_opened': DroppedDataAnalyticsContext & {
    focused: boolean;
    tab: string;
    // Set when an annotations band chip or pinned marker opened the drawer
    annotation_count?: number;
    categories?: string[];
    entry_point?: 'band' | 'marker';
  };
  'explore.chart_context.tab_selected': DroppedDataAnalyticsContext & {tab: string};
  'explore.confidence.layer_toggled': DroppedDataAnalyticsContext & {selected: boolean};
  'explore.dropped_data.ask_seer_clicked': DroppedDataAnalyticsContext & {
    outcome: string;
    reason: string;
  };
  'explore.dropped_data.drawer_opened': DroppedDataAnalyticsContext;
  'explore.dropped_data.legend_outcome_toggled': DroppedDataAnalyticsContext & {
    outcome: string;
    selected: boolean;
  };
  'explore.dropped_data.outcome_filter_changed': DroppedDataAnalyticsContext & {
    kinds: string[];
    scope: 'unexpected' | 'all' | 'custom';
  };
  'explore.floating_trigger.clear_selection': {organization: Organization};
  'explore.floating_trigger.compare_attribute_breakdowns': {organization: Organization};
  'explore.floating_trigger.zoom_in': {organization: Organization};
  'explore.share_link_copied': {
    frozen_relative_period: boolean;
    organization: Organization;
    traceItemDataset: TraceItemDataset;
  };
  'explore.table_exported': {
    export_type: 'browser_sync' | 'export_download';
    organization: Organization;
    query: string;
    sort: string[];
    traceItemDataset: TraceItemDataset;
    end?: string;
    environment?: string[];
    export_file_format?: 'csv' | 'jsonl';
    export_row_limit?: number;
    field?: string[];
    project?: number[];
    start?: string;
    statsPeriod?: string;
    statsPeriodEnd?: string;
    statsPeriodStart?: string;
  };
  'explore.visualize.transformation.added': TransformationAnalyticsContext & {
    transformation_type: TransformationType;
  };
  'explore.visualize.transformation.factor_changed': TransformationAnalyticsContext & {
    factor: number | null;
  };
  'explore.visualize.transformation.method_changed': TransformationAnalyticsContext &
    (
      | {method: 'zero' | 'locf' | 'linear'; transformation_type: 'fill'}
      | {method: 'sma' | 'ema' | 'asap'; transformation_type: 'smooth'}
    );
  'explore.visualize.transformation.removed': TransformationAnalyticsContext & {
    transformation_type: TransformationType | 'unsupported';
  };
  'explore.visualize.transformation.reordered': TransformationAnalyticsContext & {
    target_index: number;
    target_type: TransformationType;
    transformation_type: TransformationType;
  };
  'explore.visualize.transformation.type_changed': TransformationAnalyticsContext & {
    previous_type: TransformationType;
    transformation_type: TransformationType;
  };
  'explore.visualize.transformation.window_changed': TransformationAnalyticsContext & {
    method: 'sma' | 'ema' | 'asap';
    window: number | null;
  };
};

type ExploreAnalyticsEventKey = keyof ExploreAnalyticsEventParameters;

export const exploreAnalyticsEventMap = {
  'explore.chart_context.annotation_chart_clicked':
    'Explore: Chart Context Annotation Chart Clicked',
  'explore.chart_context.annotation_page_changed':
    'Explore: Chart Context Annotation Page Changed',
  'explore.chart_context.annotation_release_clicked':
    'Explore: Chart Context Annotation Release Clicked',
  'explore.chart_context.annotation_sort_changed':
    'Explore: Chart Context Annotation Sort Changed',
  'explore.chart_context.annotation_types_changed':
    'Explore: Chart Context Annotation Types Changed',
  'explore.chart_context.drawer_opened': 'Explore: Chart Context Drawer Opened',
  'explore.chart_context.tab_selected': 'Explore: Chart Context Tab Selected',
  'explore.confidence.layer_toggled': 'Explore: Confidence Layer Toggled',
  'explore.dropped_data.ask_seer_clicked': 'Explore: Dropped Data Ask Seer Clicked',
  'explore.dropped_data.drawer_opened': 'Explore: Dropped Data Drawer Opened',
  'explore.dropped_data.legend_outcome_toggled':
    'Explore: Dropped Data Legend Outcome Toggled',
  'explore.dropped_data.outcome_filter_changed':
    'Explore: Dropped Data Outcome Filter Changed',
  'explore.floating_trigger.clear_selection': 'Explore: Floating Trigger Clear Selection',
  'explore.floating_trigger.compare_attribute_breakdowns':
    'Explore: Floating Trigger Compare Attribute Breakdowns',
  'explore.floating_trigger.zoom_in': 'Explore: Floating Trigger Zoom In',
  'explore.share_link_copied': 'Explore: Share Link Copied',
  'explore.table_exported': 'Explore: Table Exported',
  'explore.visualize.transformation.added': 'Explore: Visualize Transformation Added',
  'explore.visualize.transformation.factor_changed':
    'Explore: Visualize Transformation Factor Changed',
  'explore.visualize.transformation.method_changed':
    'Explore: Visualize Transformation Method Changed',
  'explore.visualize.transformation.removed': 'Explore: Visualize Transformation Removed',
  'explore.visualize.transformation.reordered':
    'Explore: Visualize Transformation Reordered',
  'explore.visualize.transformation.type_changed':
    'Explore: Visualize Transformation Type Changed',
  'explore.visualize.transformation.window_changed':
    'Explore: Visualize Transformation Window Changed',
} satisfies Record<ExploreAnalyticsEventKey, string | null>;
