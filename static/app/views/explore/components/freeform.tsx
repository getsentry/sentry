import type {ReactNode} from 'react';
import {IconAdd} from '@sentry/icons/add';
import {IconWarning} from '@sentry/icons/warning';

import {Tag} from '@sentry/scraps/badge';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {DurationUnit, FractionUnit, SizeUnit} from 'sentry/utils/discover/fields';
import {NONE_UNIT} from 'sentry/views/explore/metrics/constants';
import type {TraceMetricTypeValue} from 'sentry/views/explore/metrics/types';

// Freeform values let users pick a value that hasn't been sent yet, so a widget
// can be set up before its data arrives.

export interface FreeformTypeChoice<T extends string> {
  description: string;
  label: string;
  value: T;
}

export const FREEFORM_METRIC_TYPES: Array<FreeformTypeChoice<TraceMetricTypeValue>> = [
  {value: 'counter', label: t('Counter'), description: t('Counts occurrences')},
  {value: 'gauge', label: t('Gauge'), description: t('Tracks a value over time')},
  {
    value: 'distribution',
    label: t('Distribution'),
    description: t('Records values for percentiles'),
  },
];

/**
 * Units a freeform metric can be saved with.
 */
export const FREEFORM_METRIC_UNITS: Array<FreeformTypeChoice<string>> = [
  {value: NONE_UNIT, label: NONE_UNIT, description: t('No unit')},
  ...Object.values(DurationUnit).map(unit => ({
    value: unit,
    label: unit,
    description: t('Duration'),
  })),
  ...Object.values(SizeUnit).map(unit => ({
    value: unit,
    label: unit,
    description: t('Size'),
  })),
  ...Object.values(FractionUnit).map(unit => ({
    value: unit,
    label: unit,
    description: t('Fraction'),
  })),
];

/**
 * Returns trimmed name if it is a freeform name, otherwise returns null
 */
export function getFreeformName(
  name: string,
  existingNames: Iterable<string>
): string | null {
  const trimmedName = name.trim();
  if (!trimmedName) {
    return null;
  }

  const lowerName = trimmedName.toLowerCase();
  for (const existing of existingNames) {
    if (existing.toLowerCase() === lowerName) {
      return null;
    }
  }
  return trimmedName;
}

const VALID_FREEFORM_METRIC_NAME = /^[\w.]+$/;

/**
 * Metric names may only contain letters, numbers, underscores and periods.
 */
export function isValidFreeformMetricName(name: string): boolean {
  return VALID_FREEFORM_METRIC_NAME.test(name);
}

export const INVALID_FREEFORM_METRIC_NAME_REASON = t(
  'Metric names can only contain letters, numbers, underscores and periods'
);

export function InvalidFreeformOptionLabel({children}: {children: ReactNode}) {
  return (
    <Flex gap="sm" align="center" minWidth="0">
      <IconWarning size="xs" variant="danger" />
      <Text ellipsis variant="danger">
        {children}
      </Text>
    </Flex>
  );
}

export function FreeformOptionLabel({children}: {children: ReactNode}) {
  return (
    <Flex gap="sm" align="center" minWidth="0">
      <IconAdd size="xs" />
      <Text ellipsis>{children}</Text>
    </Flex>
  );
}

export function FreeformName({name}: {name: string}) {
  return <Text bold>{`"${name}"`}</Text>;
}

export function FreeformTypeDescription({children}: {children: ReactNode}) {
  return (
    <Text size="sm" variant="muted">
      {children}
    </Text>
  );
}

export function NoRecentDataTag() {
  return <Tag variant="muted">{t('No recent data')}</Tag>;
}
