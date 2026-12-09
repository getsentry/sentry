import type {CalendarProps} from 'react-date-range';
import {Calendar} from 'react-date-range';

import {CalendarStylesWrapper} from './calendarStylesWrapper';

export interface DatePickerProps extends CalendarProps {}

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function DatePicker(props: DatePickerProps) {
  return (
    <CalendarStylesWrapper>
      <Calendar {...props} />
    </CalendarStylesWrapper>
  );
}
