import type {DropdownOption} from 'sentry/components/discover/transactionsList';
import {t} from 'sentry/locale';
import type {QueryValue} from 'sentry/utils/queryString';
import {parseAsScalar} from 'sentry/utils/url/parseAsScalar';
import {loadQueryParams} from 'sentry/utils/url/queryParamsFromLocation';
import {TransactionFilterOptions} from 'sentry/views/performance/transactionSummary/utils';

const segmentSpansListSortParsers = {
  showTransactions: parseAsScalar.withDefault(TransactionFilterOptions.SLOW),
};

export function getEAPSegmentSpansListSort(
  showTransactionsParam: QueryValue,
  spanCategory?: string
): {options: DropdownOption[]; selected: DropdownOption} {
  const sortOptions = getEAPFilterOptions(spanCategory);
  const {showTransactions} = loadQueryParams(segmentSpansListSortParsers, {
    showTransactions: showTransactionsParam,
  });
  const selectedSort =
    sortOptions.find(opt => opt.value === showTransactions) || sortOptions[0]!;
  return {selected: selectedSort, options: sortOptions};
}

function getEAPFilterOptions(spanCategory?: string): DropdownOption[] {
  return [
    {
      sort: {kind: 'asc', field: 'span.duration'},
      value: TransactionFilterOptions.FASTEST,
      label: spanCategory
        ? t('Fastest %s Transactions', spanCategory)
        : t('Fastest Transactions'),
    },
    {
      sort: {kind: 'desc', field: 'span.duration'},
      value: TransactionFilterOptions.SLOW,
      label: spanCategory
        ? t('Slow %s Transactions (p95)', spanCategory)
        : t('Slow Transactions (p95)'),
    },
    {
      sort: {kind: 'desc', field: 'span.duration'},
      value: TransactionFilterOptions.OUTLIER,
      label: spanCategory
        ? t('Outlier %s Transactions (p100)', spanCategory)
        : t('Outlier Transactions (p100)'),
    },
    {
      sort: {kind: 'desc', field: 'timestamp'},
      value: TransactionFilterOptions.RECENT,
      // The category does not apply to this option
      label: t('Recent Transactions'),
    },
  ];
}

export const SEGMENT_SPANS_CURSOR = 'segmentSpansCursor';
