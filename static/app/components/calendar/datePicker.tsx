import type {CalendarProps} from 'react-date-range';
import {Calendar} from 'react-date-range';

import {CalendarStylesWrapper} from './calendarStylesWrapper';

export interface DatePickerProps extends CalendarProps {}

export default function DatePicker(props: DatePickerProps) {
  return (
    <CalendarStylesWrapper>
      <Calendar {...props} />
    </CalendarStylesWrapper>
  );
}
