import type {ReactNode} from 'react';

import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import type {ParsedFunction} from 'sentry/utils/discover/fields';
import {FieldKind, FieldValueType} from 'sentry/utils/fields/types';
import {FieldValueKind} from 'sentry/views/discover/table/types';

interface TypeBadgeProps {
  deprecatedFields?: ReactNode[];
  func?: ParsedFunction;
  isLogicFilter?: boolean;
  kind?: FieldKind;
  label?: ReactNode;
  valueKind?: FieldValueKind;
  valueType?: FieldValueType;
}

export function TypeBadge({
  func,
  kind,
  valueType,
  isLogicFilter,
  valueKind,
  deprecatedFields,
  label,
}: TypeBadgeProps) {
  if (label && deprecatedFields?.includes(label)) {
    return <Text variant="danger">{t('deprecated')}</Text>;
  }

  if (
    defined(func) ||
    kind === FieldKind.FUNCTION ||
    valueKind === FieldValueKind.FUNCTION ||
    valueKind === FieldValueKind.NUMERIC_METRICS
  ) {
    return <Text variant="success">{t('f(x)')}</Text>;
  }

  if (valueType === FieldValueType.BOOLEAN || kind === FieldKind.BOOLEAN) {
    return <Text variant="promotion">{t('boolean')}</Text>;
  }

  if (valueType === FieldValueType.DATE) {
    return <Text variant="danger">{t('date')}</Text>;
  }

  if (valueType === FieldValueType.DURATION) {
    return <Text variant="danger">{t('duration')}</Text>;
  }

  if (valueType === FieldValueType.INTEGER) {
    return <Text variant="accent">{t('integer')}</Text>;
  }

  if (valueType === FieldValueType.PERCENTAGE) {
    return <Text variant="promotion">{t('percentage')}</Text>;
  }

  if (valueType === FieldValueType.SIZE) {
    return <Text variant="success">{t('size')}</Text>;
  }

  if (valueType === FieldValueType.RATE) {
    return <Text variant="warning">{t('rate')}</Text>;
  }

  if (valueType === FieldValueType.PERCENT_CHANGE) {
    return <Text variant="danger">{t('percent change')}</Text>;
  }

  if (valueType === FieldValueType.SCORE) {
    return <Text variant="accent">{t('score')}</Text>;
  }

  if (valueType === FieldValueType.CURRENCY) {
    return <Text variant="success">{t('currency')}</Text>;
  }

  if (
    kind === FieldKind.MEASUREMENT ||
    valueType === FieldValueType.NUMBER ||
    valueKind === FieldValueKind.METRICS
  ) {
    return <Text variant="warning">{t('number')}</Text>;
  }

  if (valueType === FieldValueType.ARRAY || kind === FieldKind.ARRAY) {
    return <Text variant="success">{t('array')}</Text>;
  }

  if (valueType === FieldValueType.STRING || kind === FieldKind.TAG) {
    return <Text variant="accent">{t('string')}</Text>;
  }

  if (
    valueKind === FieldValueKind.FIELD ||
    valueKind === FieldValueKind.BREAKDOWN ||
    valueKind === FieldValueKind.MEASUREMENT ||
    valueKind === FieldValueKind.CUSTOM_MEASUREMENT
  ) {
    return <Text variant="accent">{t('field')}</Text>;
  }

  if (valueKind === FieldValueKind.TAG) {
    return <Text variant="warning">{t('tag')}</Text>;
  }

  if (valueKind === FieldValueKind.EQUATION) {
    return <Text variant="muted">{t('equation')}</Text>;
  }

  if (isLogicFilter) {
    return <Text variant="promotion">{t('logic')}</Text>;
  }

  return null;
}
