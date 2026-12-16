import type {ReactNode} from 'react';
import {useState} from 'react';

import {scoreOption} from './filter';
import type {SelectValue} from './types';

export const CREATE_KEY = 'create';

export type OptionRow<T> = {key: string; option: T};
type OptionSection<T> = {key: string; rows: Array<OptionRow<T>>; label?: ReactNode};
type OptionEntry<T> = OptionRow<T> | OptionSection<T>;
type OptionGroup<T> = OptionSection<T> | {rows: Array<OptionRow<T>>};
type FilterOption<T> = ((option: T, input: string) => boolean) | null;

type Options<T> = ReadonlyArray<T | {options: readonly T[]; label?: ReactNode}>;

function matchesValue<TValue>(
  optionValue: TValue,
  value: TValue | null,
  isValueEqual?: (a: TValue, b: TValue) => boolean
) {
  return value != null && optionValue != null && isValueEqual
    ? isValueEqual(optionValue, value)
    : optionValue === value;
}

function indexOptions<TValue, TOption extends SelectValue<TValue>>(
  options: Options<TOption>,
  previousRows: ReadonlyArray<OptionRow<TOption>>,
  nextId: number,
  isValueEqual?: (a: TValue, b: TValue) => boolean
) {
  const keysByValue = new Map<TValue, string[]>();
  for (const {key, option} of previousRows) {
    const keys = keysByValue.get(option.value) ?? [];
    keys.push(key);
    keysByValue.set(option.value, keys);
  }
  const used = new Set<string>();
  const rows: Array<OptionRow<TOption>> = [];

  function indexOption(option: TOption) {
    const previousKey =
      keysByValue.get(option.value)?.find(key => !used.has(key)) ??
      (isValueEqual &&
        option.value != null &&
        previousRows.find(
          row =>
            !used.has(row.key) &&
            matchesValue(row.option.value, option.value, isValueEqual)
        )?.key);
    const key = previousKey || `option-${nextId++}`;
    used.add(key);
    const row = {key, option};
    rows.push(row);
    return row;
  }

  const entries = options.map<OptionEntry<TOption>>((entry, index) =>
    'options' in entry
      ? {
          key: `section:${index}`,
          label: entry.label,
          rows: entry.options.map(indexOption),
        }
      : indexOption(entry)
  );
  return {options, entries, rows, nextId};
}

function filterRows<TValue, TOption extends SelectValue<TValue>>(
  rows: Array<OptionRow<TOption>>,
  query: string,
  filterOption: FilterOption<TOption> | undefined
) {
  if (filterOption === null) {
    return rows;
  }
  if (filterOption) {
    return rows.filter(row => filterOption(row.option, query));
  }
  if (!query) {
    return rows;
  }
  return rows
    .map(row => ({row, score: scoreOption(row.option, query)}))
    .filter(({score}) => score > 0)
    .toSorted((a, b) => b.score - a.score)
    .map(({row}) => row);
}

function filterEntries<TValue, TOption extends SelectValue<TValue>>(
  entries: Array<OptionEntry<TOption>>,
  query: string,
  filterOption: FilterOption<TOption> | undefined
): Array<OptionEntry<TOption>> {
  const groups: Array<OptionGroup<TOption>> = [];
  for (const entry of entries) {
    const last = groups.at(-1);
    if ('rows' in entry) {
      groups.push(entry);
    } else if (last && !('key' in last)) {
      last.rows.push(entry);
    } else {
      groups.push({rows: [entry]});
    }
  }

  return groups.flatMap<OptionEntry<TOption>>(group => {
    const rows = filterRows(group.rows, query, filterOption);
    if (!('key' in group)) {
      return rows;
    }
    return rows.length > 0 ? [{...group, rows}] : [];
  });
}

export function useOptionIndex<TValue, TOption extends SelectValue<TValue>>(
  options: Options<TOption>,
  {
    creatable,
    filterOption,
    isValueEqual,
    loading,
    query,
    values,
  }: {
    query: string;
    values: ReadonlyArray<TValue | null>;
    creatable?: boolean;
    filterOption?: FilterOption<TOption>;
    isValueEqual?: (a: TValue, b: TValue) => boolean;
    loading?: boolean;
  }
) {
  const [previousIndex, setIndex] = useState(() =>
    indexOptions(options, [], 0, isValueEqual)
  );
  const index =
    options === previousIndex.options
      ? previousIndex
      : indexOptions(options, previousIndex.rows, previousIndex.nextId, isValueEqual);
  if (index !== previousIndex) {
    setIndex(index);
  }

  const findRow = (value: TValue | null) =>
    index.rows.find(row => matchesValue(row.option.value, value, isValueEqual));

  const selectedRows = values.flatMap<{
    option: SelectValue<TValue> | TOption;
    key?: string;
  }>(value => {
    const existing = findRow(value);
    if (existing) {
      return [existing];
    }
    if (creatable && value != null) {
      return [{option: {value, label: String(value)}, key: undefined}];
    }
    return [];
  });

  const normalizedQuery = query.toLowerCase();
  const canCreate =
    creatable &&
    query !== '' &&
    !loading &&
    ![...index.rows, ...selectedRows].some(({option}) =>
      [option.label, option.value, option.textValue].some(
        value => typeof value === 'string' && value.toLowerCase() === normalizedQuery
      )
    );

  return {
    visibleEntries: filterEntries(index.entries, query, filterOption),
    rows: index.rows,
    selectedRows,
    canCreate,
  };
}
