import type {ReactNode} from 'react';

import {Tag} from '@sentry/scraps/badge';
import {formatDateTime} from '@sentry/scraps/dateTime';
import type {TagVariant} from '@sentry/scraps/theme';

import {formatTimeRange} from 'sentry/components/charts/formatChartDateTime';
import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import {getExactDuration} from 'sentry/utils/duration/getExactDuration';

import {ANNOTATION_CATEGORIES} from './categories';
import type {TimeseriesAnnotation} from './timeseriesAnnotation';
import type {AnnotationItem} from './types';

const SEVERITY_TAGS: Record<
  TimeseriesAnnotation['severity'],
  {label: string; variant: TagVariant}
> = {
  low: {label: t('Low'), variant: 'muted'},
  medium: {label: t('Medium'), variant: 'warning'},
  high: {label: t('High'), variant: 'danger'},
};

export function formatAnnotationTime(
  {start, end}: AnnotationItem,
  timezone: string
): string {
  const startTime = formatDateTime(start, {timezone, showTimezone: true});
  if (end === 'ongoing') {
    return t('%s - Ongoing', startTime);
  }
  if (defined(end) && end > start) {
    return `${formatTimeRange(start, end, timezone)} (${getExactDuration((end - start) / 1000)})`;
  }
  return startTime;
}

interface AnnotationSummary {
  heading: string;
  description?: string;
  tag?: ReactNode;
}

export function summarizeAnnotation(item: AnnotationItem): AnnotationSummary {
  switch (item.category) {
    case 'release':
      return {
        heading: ANNOTATION_CATEGORIES[item.category].itemLabel,
        description: item.title,
      };
    case 'feature_flag_change':
      return {heading: item.title};
    default: {
      const severity = item.severity ? SEVERITY_TAGS[item.severity] : undefined;
      return {
        heading: ANNOTATION_CATEGORIES[item.category].itemLabel,
        description: item.title,
        tag: severity ? <Tag variant={severity.variant}>{severity.label}</Tag> : null,
      };
    }
  }
}
