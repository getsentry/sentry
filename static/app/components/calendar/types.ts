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
   * Focus the calendar when it mounts. Ignored on touch devices, where focus opens
   * the platform picker.
   */
  autoFocus?: boolean;
  endDate?: Date;
  maxDate?: Date;
  /**
   * The most days the last day can be after the first.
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
  size?: 'md' | 'sm' | 'xs';
  /**
   * Shows and reports seconds.
   */
  withSeconds?: boolean;
}
