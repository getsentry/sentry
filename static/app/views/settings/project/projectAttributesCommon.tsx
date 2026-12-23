import {t} from 'sentry/locale';
import {FieldValueType} from 'sentry/utils/fields/types';
import * as qs from 'sentry/utils/url/qs';
import type {
  TraceItemAttribute,
  TraceItemAttributeType,
} from 'sentry/views/explore/utils/traceItemAttributeKeysOptions';

export type AttributeDataset = 'spans' | 'logs' | 'tracemetrics';

export const DATASET_LABELS: Record<AttributeDataset, string> = {
  spans: t('Spans'),
  logs: t('Logs'),
  tracemetrics: t('Metrics'),
};

type AttributeUnit = 'byte' | 'currency' | 'millisecond' | 'percentage' | 'second';

export const UNIT_LABELS: Record<AttributeUnit, string> = {
  byte: t('Bytes'),
  currency: t('Currency'),
  millisecond: t('Milliseconds'),
  percentage: t('Percentage'),
  second: t('Seconds'),
};

export interface Attribute extends Pick<
  TraceItemAttribute,
  'attributeSource' | 'attributeType' | 'name'
> {
  datasets: AttributeDataset[];
  context?: {
    brief?: string;
    details?: string[];
    examples?: Array<string | number | boolean>;
    isConvention?: boolean;
    isCustom?: boolean;
    isDeprecated?: boolean;
    isInOtel?: boolean;
    isProjectScoped?: boolean;
    replacementAttribute?: string;
    unit?: AttributeUnit;
  };
}

interface AttributeDatasetStats {
  cardinality: number | null;
  lastSeen: string | null;
  modifiedCount?: number | null;
}

interface AttributeChangelogEntry {
  version: string;
  description?: string;
  prs?: number[];
}

export interface AttributeDetails extends Attribute {
  isEditable: boolean;
  lastSeen: string | null;
  stats: Partial<Record<AttributeDataset, AttributeDatasetStats>>;
  changelog?: AttributeChangelogEntry[];
}

export const ATTRIBUTE_VALUE_TYPES: Record<TraceItemAttributeType, FieldValueType> = {
  string: FieldValueType.STRING,
  number: FieldValueType.NUMBER,
  boolean: FieldValueType.BOOLEAN,
  array: FieldValueType.ARRAY,
};

export const ATTRIBUTES_STATS_PERIOD = '14d';
export const ATTRIBUTES_STATS_PERIOD_LABEL = t('Last 14 days');

export function isAttributeType(
  value: string | undefined
): value is TraceItemAttributeType {
  return value !== undefined && Object.hasOwn(ATTRIBUTE_VALUE_TYPES, value);
}

interface AttributeDetailsTargetOptions {
  attributeName: string;
  attributeType: TraceItemAttributeType;
  organizationSlug: string;
  projectSlug: string;
  attributeSource?: TraceItemAttribute['attributeSource']['source_type'];
}

export function getAttributeDetailsTarget({
  attributeName,
  attributeSource,
  attributeType,
  organizationSlug,
  projectSlug,
}: AttributeDetailsTargetOptions) {
  return {
    pathname: `/settings/${organizationSlug}/projects/${projectSlug}/attributes/${attributeType}/${encodeURIComponent(attributeName)}/`,
    search: qs.stringifySearch({source: attributeSource}),
  };
}
