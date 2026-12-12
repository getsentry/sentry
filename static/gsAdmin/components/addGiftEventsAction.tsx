import {useEffect, useState} from 'react';

import {TextField} from 'sentry/components/forms/fields/textField';
import {DataCategory} from 'sentry/types/core';
import {toTitleCase} from 'sentry/utils/string/toTitleCase';

import type {AdminConfirmRenderProps} from 'admin/components/adminConfirmationModal';
import type {BilledDataCategoryInfo, Subscription} from 'getsentry/types';
import {
  getPlanCategoryName,
  isByteCategory,
  isContinuousProfiling,
  isEmergeCategory,
} from 'getsentry/utils/dataCategory';

export function getFreeEventsKey(dataCategory: DataCategory) {
  return `addFree${toTitleCase(dataCategory, {allowInnerUpperCase: true})}`;
}

type Props = AdminConfirmRenderProps & {
  billedCategoryInfo: BilledDataCategoryInfo | null;
  dataCategory: DataCategory;
  subscription: Subscription;
};

function coerceValue(value: string) {
  const intValue = parseInt(value, 10);

  return isNaN(intValue) || intValue < 0 ? undefined : intValue;
}

function getLabel(dataCategory: DataCategory, categoryName: string, multiplier: number) {
  if (isByteCategory(dataCategory)) {
    return `How many ${categoryName} in GB?`;
  }
  if (isContinuousProfiling(dataCategory)) {
    return 'How many profile hours?';
  }
  if (isEmergeCategory(dataCategory)) {
    return `How many ${categoryName}?`;
  }

  const multiples =
    multiplier > 1 ? ` in multiples of ${multiplier.toLocaleString()}s` : '';
  return `How many ${categoryName}${multiples}? (50 is ${(50 * multiplier).toLocaleString()} ${categoryName})`;
}

function getUnit(dataCategory: DataCategory, total: number) {
  if (dataCategory === DataCategory.SIZE_ANALYSIS) {
    return total === 1 ? ' build' : ' builds';
  }
  if (isByteCategory(dataCategory)) {
    return ' GB';
  }
  if (isContinuousProfiling(dataCategory)) {
    return total === 1 ? ' hour' : ' hours';
  }
  return '';
}

/**
 * Rendered as part of a openAdminConfirmModal call
 */
export function AddGiftEventsAction({
  billedCategoryInfo,
  dataCategory,
  subscription,
  onConfirm,
  setConfirmCallback,
  disableConfirmButton,
}: Props) {
  const [freeEvents, setFreeEvents] = useState<number>();

  const multiplier = billedCategoryInfo?.freeEventsMultiple ?? 0;
  const total = (freeEvents ?? 0) * multiplier;

  useEffect(() => {
    setConfirmCallback(params =>
      onConfirm?.({[getFreeEventsKey(dataCategory)]: total, ...params})
    );
  }, [setConfirmCallback, onConfirm, dataCategory, total]);

  const categoryName = getPlanCategoryName({
    plan: subscription.planDetails,
    category: dataCategory,
    capitalize: false,
  });

  return (
    <TextField
      autoFocus
      inline={false}
      stacked
      flexibleControlStateSize
      data-test-id={`num-free-${dataCategory}`}
      label={getLabel(dataCategory, categoryName, multiplier)}
      help={`Total: ${total.toLocaleString()}${getUnit(dataCategory, total)}`}
      name={dataCategory}
      inputMode="numeric"
      pattern="[0-9]*"
      value={freeEvents ? freeEvents.toString() : ''}
      onChange={(value: string) => {
        const coercedValue = coerceValue(value);
        disableConfirmButton(coercedValue === 0);
        setFreeEvents(coercedValue);
      }}
    />
  );
}
