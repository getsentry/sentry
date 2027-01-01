import {lazy, Suspense} from 'react';

import {useMedia} from '@sentry/scraps/useMedia';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Placeholder} from 'sentry/components/placeholder';

import {NativeDateField, NativeDatePicker, NativeTimeField} from './nativePickers';
import {PickerLocaleProvider} from './pickerLocaleProvider';
import type {
  DateFieldProps,
  DatePickerProps,
  DateRangePickerProps,
  TimeFieldProps,
} from './types';

export {TimezoneControl} from './timezoneControl';

// Explicity set component type to avoid complex React.lazy type
const LazyDatePicker: React.FC<DatePickerProps> = lazy(() => import('./datePicker'));
const LazyDateRangePicker: React.FC<DateRangePickerProps> = lazy(
  () => import('./dateRangePicker')
);
const LazyDateField: React.FC<DateFieldProps> = lazy(() => import('./dateField'));
const LazyTimeField: React.FC<TimeFieldProps> = lazy(() => import('./timeField'));

/**
 * Phones and tablets have date and time pickers that people already know and that are
 * easier to use by touch, so the inputs open those instead.
 */
function useHasPlatformPicker() {
  return useMedia('(pointer: coarse)');
}

function CalendarSuspenseWrapper({children}: {children: React.ReactNode}) {
  return (
    <Suspense
      fallback={
        <Placeholder width="304px" height="292px">
          <LoadingIndicator />
        </Placeholder>
      }
    >
      <PickerLocaleProvider>{children}</PickerLocaleProvider>
    </Suspense>
  );
}

export function DatePicker(props: DatePickerProps) {
  if (useHasPlatformPicker()) {
    return <NativeDatePicker {...props} />;
  }
  return (
    <CalendarSuspenseWrapper>
      <LazyDatePicker {...props} />
    </CalendarSuspenseWrapper>
  );
}

/**
 * Selects a range in a calendar. Platforms have no picker for ranges, so this renders
 * nothing on touch devices. Pair it with a `DateField` for each end of the range.
 */
export function DateRangePicker(props: DateRangePickerProps) {
  if (useHasPlatformPicker()) {
    return null;
  }
  return (
    <CalendarSuspenseWrapper>
      <LazyDateRangePicker {...props} />
    </CalendarSuspenseWrapper>
  );
}

export function DateField(props: DateFieldProps) {
  if (useHasPlatformPicker()) {
    return <NativeDateField {...props} />;
  }
  return (
    <Suspense fallback={<Placeholder height="28px" />}>
      <PickerLocaleProvider>
        <LazyDateField {...props} />
      </PickerLocaleProvider>
    </Suspense>
  );
}

export function TimeField(props: TimeFieldProps) {
  if (useHasPlatformPicker()) {
    return <NativeTimeField {...props} />;
  }
  return (
    <Suspense fallback={<Placeholder height="28px" />}>
      <PickerLocaleProvider>
        <LazyTimeField {...props} />
      </PickerLocaleProvider>
    </Suspense>
  );
}
