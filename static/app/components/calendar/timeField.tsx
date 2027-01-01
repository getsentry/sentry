import {useMemo, useRef} from 'react';
import {parseTime} from '@internationalized/date';
import {useTimeField} from '@react-aria/datepicker';
import {useLocale} from '@react-aria/i18n';
import {type TimeValue, useTimeFieldState} from '@react-stately/datepicker';

import {useClock} from '@sentry/scraps/dateTime';

import {SegmentedField} from './segmentedField';
import type {TimeFieldProps} from './types';

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function TimeField({
  value,
  onChange,
  onBlur,
  disabled,
  withSeconds,
  size = 'md',
  'aria-invalid': isInvalid,
  'aria-label': ariaLabel,
}: TimeFieldProps) {
  const ref = useRef<HTMLDivElement>(null);
  const {locale} = useLocale();
  const clock = useClock();
  // The field state resets, and drops what is being typed, for every new `Time` object
  const timeValue = useMemo(() => parseTime(value), [value]);

  const props = {
    'aria-label': ariaLabel,
    value: timeValue,
    granularity: withSeconds ? ('second' as const) : ('minute' as const),
    hourCycle: clock === '24' ? (24 as const) : (12 as const),
    shouldForceLeadingZeros: true,
    isDisabled: disabled,
    isInvalid,
    onChange: (time: TimeValue | null) => {
      const newValue = time?.toString().slice(0, withSeconds ? 8 : 5);
      if (newValue && newValue !== value) {
        onChange(newValue);
      }
    },
    onBlur: () => {
      // Show the time that is actually used instead of leaving cleared segments empty
      if (state.segments.some(segment => segment.isPlaceholder)) {
        state.setValue(state.value);
      }
      onBlur?.();
    },
  };
  const state = useTimeFieldState({...props, locale});
  const {fieldProps} = useTimeField(props, state, ref);

  return (
    <SegmentedField
      {...fieldProps}
      ref={ref}
      size={size}
      state={state}
      aria-invalid={isInvalid || undefined}
    />
  );
}
