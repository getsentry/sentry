export type FieldSize = 'md' | 'sm' | 'xs';

export interface DatePickerProps {
  /**
   * Called with midnight of the selected day in the system timezone.
   */
  onChange: (date: Date) => void;
  'aria-label'?: string;
  date?: Date;
  maxDate?: Date;
  minDate?: Date;
}

export interface DateFieldProps {
  'aria-label': string;
  /**
   * Called with midnight of the entered day in the system timezone. Not called while the
   * date is incomplete. A day outside of the min and max date becomes the nearest one
   * that can be selected once the field loses focus.
   */
  onChange: (date: Date) => void;
  'aria-invalid'?: boolean;
  date?: Date;
  maxDate?: Date;
  minDate?: Date;
  size?: FieldSize;
}

export interface DateRange {
  endDate: Date;
  startDate: Date;
}

export interface DateRangePickerProps {
  /**
   * Called with midnight of the first and last selected day in the system timezone.
   * Selecting the first day reports it as a one-day range until the last day is selected.
   */
  onChange: (range: DateRange) => void;
  /**
   * Focus the calendar when it mounts.
   */
  autoFocus?: boolean;
  endDate?: Date;
  maxDate?: Date;
  /**
   * The most days that can be selected, including the first and last one.
   */
  maxDateRange?: number;
  minDate?: Date;
  startDate?: Date;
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
