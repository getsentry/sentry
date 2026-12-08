import {useCallback, useEffect, useState} from 'react';

import {TextField} from 'sentry/components/forms/fields/textField';
import {DataCategory} from 'sentry/types/core';
import {toTitleCase} from 'sentry/utils/string/toTitleCase';

import type {
  AdminConfirmParams,
  AdminConfirmRenderProps,
} from 'admin/components/adminConfirmationModal';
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

  if (isNaN(intValue) || intValue < 0) {
    return;
  }

  return intValue;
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
  const [freeEvents, setFreeEvents] = useState<number | undefined>(undefined);

  const calculatedTotal = freeEvents
    ? freeEvents * (billedCategoryInfo?.freeEventsMultiple ?? 0)
    : 0;

  const handleConfirm = useCallback(
    (params: AdminConfirmParams) => {
      const freeEventsKey = getFreeEventsKey(dataCategory);

      onConfirm?.({[freeEventsKey]: calculatedTotal, ...params});

      setFreeEvents(0);
    },
    [calculatedTotal, dataCategory, onConfirm]
  );

  useEffect(() => {
    setConfirmCallback(handleConfirm);
  }, [setConfirmCallback, handleConfirm]);

  // disableConfirmButton changes every render, so depending on it would re-disable the button
  useEffect(() => {
    disableConfirmButton(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, []);

  const handleChange = (value: string) => {
    const coercedValue = coerceValue(value);
    disableConfirmButton(coercedValue === 0);
    setFreeEvents(coercedValue);
  };

  function getlabel() {
    const categoryName = getPlanCategoryName({
      plan: subscription.planDetails,
      category: dataCategory,
      capitalize: false,
    });

    if (isByteCategory(dataCategory)) {
      return `How many ${categoryName} in GB?`;
    }
    if (isContinuousProfiling(dataCategory)) {
      return 'How many profile hours?';
    }
    if (isEmergeCategory(dataCategory)) {
      return `How many ${categoryName}?`;
    }

    const multiplier = billedCategoryInfo?.freeEventsMultiple ?? 0;
    const addToMessage =
      multiplier > 1
        ? ` in multiples of ${multiplier.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',')}s?`
        : '?';
    return `How many ${categoryName}${addToMessage} (50 is ${(50 * multiplier).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',')} ${categoryName})`;
  }

  const total = calculatedTotal.toLocaleString();
  function getHelp() {
    let postFix = '';
    if (isContinuousProfiling(dataCategory)) {
      if (total === '1') {
        postFix = ' hour';
      } else {
        postFix = ' hours';
      }
    }
    if (isByteCategory(dataCategory)) {
      postFix = ' GB';
    }
    if (dataCategory === DataCategory.SIZE_ANALYSIS) {
      postFix = total === '1' ? ' build' : ' builds';
    }
    return `Total: ${total}${postFix}`;
  }

  return (
    <TextField
      autoFocus
      inline={false}
      stacked
      flexibleControlStateSize
      data-test-id={`num-free-${dataCategory}`}
      label={getlabel()}
      help={getHelp()}
      name={dataCategory}
      inputMode="numeric"
      pattern="[0-9]*"
      value={freeEvents && !isNaN(freeEvents) ? freeEvents.toString() : ''}
      onChange={handleChange}
    />
  );
}
