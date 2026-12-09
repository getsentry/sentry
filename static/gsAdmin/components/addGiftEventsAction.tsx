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

const WHOLE_NUMBER = /^(\d+|\d{1,3}(,\d{3})+)$/;

function parseAmount(value: string) {
  const amount = value.trim();

  return WHOLE_NUMBER.test(amount) ? Number(amount.replaceAll(',', '')) : 0;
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
  const [amount, setAmount] = useState('');

  const multiplier = billedCategoryInfo?.freeEventsMultiple ?? 0;
  const total = parseAmount(amount) * multiplier;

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
      value={amount}
      onChange={(value: string) => {
        disableConfirmButton(parseAmount(value) === 0);
        setAmount(value);
      }}
    />
  );
}
