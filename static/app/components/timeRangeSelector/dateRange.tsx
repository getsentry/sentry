import {Fragment, useState} from 'react';
import {useMatches} from 'react-router';
import styled from '@emotion/styled';
import moment from 'moment-timezone';

import {Container, Grid} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {DateField, DateRangePicker, TimeField} from 'sentry/components/calendar';
import type {DateRange as SelectedDateRange} from 'sentry/components/calendar/types';
import {MAX_PICKABLE_DAYS} from 'sentry/constants';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getEndOfDay, getInternalDate, setDateToTime} from 'sentry/utils/dates';
import {getRouteStringFromRoutes} from 'sentry/utils/getRouteStringFromRoutes';

import {getDateRangeError} from './utils';

const getTimeStringFromDate = (date: Date, format = 'HH:mm') =>
  moment(date).local().format(format);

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
  organization,
  start: startProp,
  utc,
}: Props) {
  const [now] = useState(() => new Date());

  const start = startProp ?? undefined;
  const end = endProp ?? undefined;

  const handleSelectDateRange = ({startDate, endDate}: SelectedDateRange) =>
    onChange({start: startDate, end: getEndOfDay(endDate)});

  const handleChangeDate = (field: 'start' | 'end', date: Date) => {
    const withTimeOf = (value: Date) =>
      setDateToTime(date, getTimeStringFromDate(value, 'HH:mm:ss'));

    // Without a range yet, the first date selects its whole day
    onChange({
      start: field === 'start' && start ? withTimeOf(start) : (start ?? date),
      end: field === 'end' && end ? withTimeOf(end) : (end ?? getEndOfDay(date)),
    });
  };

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

  const fieldProps = {
    error: getDateRangeError(start, end, {maxDateRange, utc}),
    minDate,
    maxDate: today,
  };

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
      <Fields columns="max-content 1fr 1fr" gap="md" align="center" padding="lg">
        <DateTimeFields
          label={t('Start')}
          dateLabel={t('Start date')}
          timeLabel={t('Start time')}
          value={start}
          {...fieldProps}
          onChangeDate={date => handleChangeDate('start', date)}
          onChangeTime={time => handleChangeTime('start', time)}
        />
        <DateTimeFields
          label={t('End')}
          dateLabel={t('End date')}
          timeLabel={t('End time')}
          value={end}
          {...fieldProps}
          onChangeDate={date => handleChangeDate('end', date)}
          onChangeTime={time => handleChangeTime('end', time)}
        />
      </Fields>
    </div>
  );
}

interface DateTimeFieldsProps {
  dateLabel: string;
  error: 'dates' | 'times' | null;
  label: string;
  maxDate: Date;
  minDate: Date;
  onChangeDate: (date: Date) => void;
  onChangeTime: (time: string) => void;
  timeLabel: string;
  value: Date | undefined;
}

function DateTimeFields({
  label,
  dateLabel,
  timeLabel,
  value,
  minDate,
  maxDate,
  error,
  onChangeDate,
  onChangeTime,
}: DateTimeFieldsProps) {
  return (
    <Fragment>
      <Text size="sm" variant="muted" aria-hidden>
        {label}
      </Text>
      <Container column={value ? undefined : '2 / -1'}>
        <DateField
          aria-label={dateLabel}
          aria-invalid={error === 'dates'}
          size="sm"
          date={value}
          minDate={minDate}
          maxDate={maxDate}
          onChange={onChangeDate}
        />
      </Container>
      {value && (
        <TimeField
          aria-label={timeLabel}
          aria-invalid={error === 'times'}
          size="sm"
          value={getTimeStringFromDate(value)}
          onChange={onChangeTime}
        />
      )}
    </Fragment>
  );
}

const Fields = styled(Grid)`
  /* Touch devices have no calendar above the fields to separate them from */
  &:not(:first-child) {
    border-top: 1px solid ${p => p.theme.tokens.border.secondary};
  }
`;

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
