import {useId, useState} from 'react';
import {useMatches} from 'react-router';
import styled from '@emotion/styled';
import moment from 'moment-timezone';

import {Checkbox} from '@sentry/scraps/checkbox';

import {DateRangePicker} from 'sentry/components/calendar';
import type {DateRange as SelectedDateRange} from 'sentry/components/calendar/types';
import {MAX_PICKABLE_DAYS} from 'sentry/constants';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getEndOfDay, getStartOfPeriodAgo, setDateToTime} from 'sentry/utils/dates';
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
   * handle UTC checkbox change
   */
  onChangeUtc: () => void;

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
  const utcInputId = useId();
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
  const minDate = getStartOfPeriodAgo('days', maxPickableDays - 1);

  return (
    <div className={className} data-test-id="date-range">
      <DateRangePicker
        autoFocus
        startDate={start}
        endDate={end}
        minDate={minDate}
        maxDate={now}
        maxDateRange={maxDateRange}
        onChange={handleSelectDateRange}
      />
      {showTimePicker && (
        <TimeAndUtcPicker>
          {start && end && (
            <TimePicker
              start={getTimeStringFromDate(start)}
              end={getTimeStringFromDate(end)}
              onChangeStart={time => handleChangeTime('start', time)}
              onChangeEnd={time => handleChangeTime('end', time)}
              hasErrors={start > end}
            />
          )}
          <UtcPicker>
            <Checkbox onChange={onChangeUtc} checked={utc || false} id={utcInputId} />
            <UtcPickerLabel htmlFor={utcInputId}>{t('UTC')}</UtcPickerLabel>
          </UtcPicker>
        </TimeAndUtcPicker>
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

const TimeAndUtcPicker = styled('div')`
  display: flex;
  align-items: center;
  gap: ${p => p.theme.space.md};
  margin: 0 ${p => p.theme.space.xl};
  padding: ${p => p.theme.space.lg} 0;
  border-top: 1px solid ${p => p.theme.tokens.border.secondary};
`;

const UtcPicker = styled('div')`
  color: ${p => p.theme.tokens.content.secondary};
  white-space: nowrap;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: ${p => p.theme.space.xs};
`;

const UtcPickerLabel = styled('label')`
  margin: 0;
  font-weight: ${p => p.theme.font.weight.sans.regular};
  color: inherit;
`;
