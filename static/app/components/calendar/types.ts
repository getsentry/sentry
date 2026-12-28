import type {Temporal} from '@js-temporal/polyfill';

export type FieldSize = 'md' | 'sm' | 'xs';

export interface DatePickerProps {
  onChange: (date: Temporal.PlainDate) => void;
  'aria-label'?: string;
  date?: Temporal.PlainDate;
  maxDate?: Temporal.PlainDate;
  minDate?: Temporal.PlainDate;
}

export interface DateFieldProps {
  'aria-label': string;
  /**
   * Not called while the date is incomplete. A day outside of the min and max date becomes
   * the nearest one that can be selected once the field loses focus.
   */
  onChange: (date: Temporal.PlainDate) => void;
  'aria-invalid'?: boolean;
  date?: Temporal.PlainDate;
  maxDate?: Temporal.PlainDate;
  minDate?: Temporal.PlainDate;
  size?: FieldSize;
}

export interface DateRange {
  endDate: Temporal.PlainDate;
  startDate: Temporal.PlainDate;
}

export interface DateRangePickerProps {
  /**
   * Selecting the first day reports it as a one-day range until the last day is selected.
   */
  onChange: (range: DateRange) => void;
  /**
   * Focus the calendar when it mounts.
   */
  autoFocus?: boolean;
  endDate?: Temporal.PlainDate;
  maxDate?: Temporal.PlainDate;
  /**
   * The most days that can be selected, including the first and last one.
   */
  maxDateRange?: number;
  minDate?: Temporal.PlainDate;
  startDate?: Temporal.PlainDate;
}

export interface TimeFieldProps {
  'aria-label': string;
  /**
   * Called with the time in 24-hour format, matching `value`. Not called while the
   * time is incomplete.
   */
  onChange: (time: string) => void;
  /**
   * Time in 24-hour format, e.g. 21:00 or 21:00:00.
   */
  value: string;
  'aria-invalid'?: boolean;
  disabled?: boolean;
  onBlur?: () => void;
  size?: FieldSize;
  /**
   * Shows and reports seconds.
   */
  withSeconds?: boolean;
}
