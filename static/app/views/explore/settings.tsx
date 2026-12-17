import {t} from 'sentry/locale';

export const CHART_HEIGHT = 300;
export const DEV_CHART_HEIGHT = 400;
export const FALLBACK_SERIES_NAME = `(${t('empty string')})`;

/**
 * Share of a chart's time range that must be low confidence before the chart
 * shows `LowConfidenceTimeSeriesBadge`.
 */
export const MOSTLY_LOW_CONFIDENCE_THRESHOLD = 0.95;
