import {useState} from 'react';
import {useMatches} from 'react-router';
import styled from '@emotion/styled';
import moment from 'moment-timezone';

import {Stack} from '@sentry/scraps/layout';

import {DateRangePicker, TimezoneControl} from 'sentry/components/calendar';
import type {DateRange as SelectedDateRange} from 'sentry/components/calendar/types';
import {MAX_PICKABLE_DAYS} from 'sentry/constants';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {
  getDateWithTimezoneInUtc,
  getEndOfDay,
  getInternalDate,
  setDateToTime,
} from 'sentry/utils/dates';
import {getRouteStringFromRoutes} from 'sentry/utils/getRouteStringFromRoutes';

import {TimePicker} from './timePicker';

const getTimeStringFromDate = (date: Date) => moment(date).local().format('HH:mm');

type ChangeData = {end?: Date; start?: Date};

type Props = {
  analyticsRoutePath: string;

  /**
   * End date value for absolute date selector
   */
  end: Date | null;
  /**
   * Callback when value changes
   */
  onChange: (data: ChangeData) => void;

  /**
   * Called when the user switches between their timezone and UTC
   */
  onChangeUtc: (utc: boolean) => void;

  /**
   * Start date value for absolute date selector
   */
  start: Date | null;

  className?: string;

  /**
   * The largest date range (ie. end date - start date) allowed
   */
  maxDateRange?: number;

  /**
   * The maximum number of days in the past you can pick
   */
  maxPickableDays?: number;

  /**
   * Just used for metrics
   */
  organization?: Organization;

  /**
   * Should we have a time selector?
   */
  showTimePicker?: boolean;

  /**
   * Use UTC
   */
  utc?: boolean | null;
};

function BaseDateRange({
  analyticsRoutePath,
  className,
  end: endProp,
  maxDateRange,
  maxPickableDays = MAX_PICKABLE_DAYS,
  onChange,
  onChangeUtc,
  organization,
  showTimePicker,
  start: startProp,
  utc,
}: Props) {
  const [now] = useState(() => new Date());

  const start = startProp ?? undefined;
  const end = endProp ?? undefined;

  const handleSelectDateRange = ({startDate, endDate}: SelectedDateRange) =>
    onChange({start: startDate, end: getEndOfDay(endDate)});

  const handleChangeTime = (field: 'start' | 'end', time: string) => {
    trackAnalytics('dateselector.time_changed', {
      organization: organization ?? null,
      field_changed: field,
      time,
      path: analyticsRoutePath,
    });

    onChange({
      start: field === 'start' && start ? setDateToTime(start, time) : start,
      end: field === 'end' && end ? setDateToTime(end, time) : end,
    });
  };

  // Restraints on the time range that you can select
  // Can't select dates in the future b/c we're not fortune tellers (yet)
  //
  // We want `maxPickableDays` - 1 (if today is Jan 5, max is 3 days, the minDate should be Jan 3)
  // Subtract additional day  because we force the end date to be inclusive,
  // so when you pick Jan 1 the time becomes Jan 1 @ 23:59:59,
  // (or really, Jan 2 @ 00:00:00 - 1 second), while the start time is at 00:00
  const today = getInternalDate(now, utc);
  // The calendar uses days in the system timezone, so don't subtract in the user's timezone
  const minDate = moment(today)
    .local()
    .subtract(maxPickableDays - 1, 'days')
    .toDate();

  return (
    <div className={className} data-test-id="date-range">
      <DateRangePicker
        autoFocus
        startDate={start}
        endDate={end}
        minDate={minDate}
        maxDate={today}
        maxDateRange={maxDateRange}
        onChange={handleSelectDateRange}
      />
      {showTimePicker && start && end && (
        <Stack gap="md" padding="lg" borderTopColor="secondary">
          <TimePicker
            start={getTimeStringFromDate(start)}
            end={getTimeStringFromDate(end)}
            onChangeStart={time => handleChangeTime('start', time)}
            onChangeEnd={time => handleChangeTime('end', time)}
            hasErrors={start > end}
          />
          <TimezoneControl
            date={getDateWithTimezoneInUtc(start, utc)}
            utc={utc ?? false}
            onChange={onChangeUtc}
          />
        </Stack>
      )}
    </div>
  );
}

function DateRangeWithAnalyticsPath(props: Omit<Props, 'analyticsRoutePath'>) {
  const matches = useMatches();
  const analyticsRoutePath = getRouteStringFromRoutes({matches});
  return <BaseDateRange {...props} analyticsRoutePath={analyticsRoutePath} />;
}

export const DateRange = styled(DateRangeWithAnalyticsPath)`
  display: flex;
  flex-direction: column;
  border-left: 1px solid ${p => p.theme.tokens.border.primary};
`;
