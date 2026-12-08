import type {TabularRow} from './types';

export function tabularValueToDate(value: TabularRow[string] | undefined): Date {
  return new Date(
    typeof value === 'string' || Array.isArray(value) ? String(value) : Number(value)
  );
}
