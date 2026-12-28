import {useRef, useState} from 'react';
import styled from '@emotion/styled';
import {CalendarDate, isSameDay, isToday} from '@internationalized/date';
import {type AriaButtonProps, useButton} from '@react-aria/button';
import {useCalendarCell, useCalendarGrid} from '@react-aria/calendar';
import {useDateFormatter} from '@react-aria/i18n';
import type {CalendarState, RangeCalendarState} from '@react-stately/calendar';
import {IconChevron} from '@sentry/icons/chevron';

import {Button} from '@sentry/scraps/button';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

// Bounds for the year select when the calendar has no min or max date
const YEARS_BEFORE_TODAY = 100;
const YEARS_AFTER_TODAY = 20;

const WEEK_COLUMNS = 'repeat(7, 1fr)';

type AnyCalendarState = CalendarState | RangeCalendarState;

interface CalendarGridProps {
  calendarProps: React.HTMLAttributes<HTMLElement>;
  nextButtonProps: AriaButtonProps;
  prevButtonProps: AriaButtonProps;
  state: AnyCalendarState;
  ref?: React.Ref<HTMLDivElement>;
}

/**
 * The month grid and its navigation, shared by the single date and range calendars.
 */
export function CalendarGrid({
  calendarProps,
  prevButtonProps,
  nextButtonProps,
  state,
  ref,
}: CalendarGridProps) {
  const {gridProps, headerProps, weekDays, weeksInMonth} = useCalendarGrid(
    {weekdayStyle: 'short'},
    state
  );

  return (
    <Stack {...calendarProps} ref={ref} minWidth="332px" padding="xl" gap="md">
      <Flex align="center" justify="between">
        <PageButton {...prevButtonProps} direction="left" />
        <Flex align="center" gap="xs">
          <MonthSelect state={state} />
          <YearSelect state={state} />
        </Flex>
        <PageButton {...nextButtonProps} direction="right" />
      </Flex>
      <Stack {...gridProps} gap="sm">
        <Grid {...headerProps} columns={WEEK_COLUMNS}>
          {weekDays.map(day => (
            <Text key={day} size="sm" variant="muted" align="center">
              {day}
            </Text>
          ))}
        </Grid>
        {Array.from({length: weeksInMonth}, (_, week) => (
          <Grid key={week} role="row" columns={WEEK_COLUMNS}>
            {state
              .getDatesInWeek(week)
              .map((date, column) =>
                date ? (
                  <CalendarCell
                    key={date.toString()}
                    date={date}
                    state={state}
                    column={column}
                  />
                ) : (
                  <div key={column} role="gridcell" />
                )
              )}
          </Grid>
        ))}
      </Stack>
    </Stack>
  );
}

function PageButton({
  direction,
  ...props
}: AriaButtonProps & {direction: 'left' | 'right'}) {
  const ref = useRef<HTMLButtonElement>(null);
  const {buttonProps} = useButton(props, ref);
  return (
    <Button
      {...buttonProps}
      ref={ref}
      size="sm"
      variant="transparent"
      aria-label={buttonProps['aria-label'] ?? ''}
      icon={<IconChevron direction={direction} />}
    />
  );
}

function MonthSelect({state}: {state: AnyCalendarState}) {
  const formatter = useDateFormatter({month: 'long', timeZone: state.timeZone});
  const {year, month: focusedMonth} = state.focusedDate;

  return (
    <HeaderSelect
      aria-label={t('Month')}
      value={focusedMonth}
      onChange={e =>
        state.setFocusedDate(state.focusedDate.set({month: Number(e.target.value)}))
      }
    >
      {Array.from({length: 12}, (_, i) => {
        const start = new CalendarDate(year, i + 1, 1);
        const end = start.add({months: 1}).subtract({days: 1});
        return (
          <option
            key={i}
            value={i + 1}
            disabled={
              (!!state.minValue && end.compare(state.minValue) < 0) ||
              (!!state.maxValue && start.compare(state.maxValue) > 0)
            }
          >
            {formatter.format(start.toDate(state.timeZone))}
          </option>
        );
      })}
    </HeaderSelect>
  );
}

function YearSelect({state}: {state: AnyCalendarState}) {
  const [currentYear] = useState(() => new Date().getFullYear());
  const firstYear = state.minValue?.year ?? currentYear - YEARS_BEFORE_TODAY;
  const lastYear = state.maxValue?.year ?? currentYear + YEARS_AFTER_TODAY;

  return (
    <HeaderSelect
      aria-label={t('Year')}
      value={state.focusedDate.year}
      onChange={e =>
        state.setFocusedDate(state.focusedDate.set({year: Number(e.target.value)}))
      }
    >
      {Array.from({length: lastYear - firstYear + 1}, (_, i) => (
        <option key={i}>{firstYear + i}</option>
      ))}
    </HeaderSelect>
  );
}

interface CalendarCellProps {
  column: number;
  date: CalendarDate;
  state: AnyCalendarState;
}

function CalendarCell({date, state, column}: CalendarCellProps) {
  const ref = useRef<HTMLDivElement>(null);
  const {cellProps, buttonProps, formattedDate, isSelected, isOutsideVisibleRange} =
    useCalendarCell({date}, state, ref);

  const range = 'highlightedRange' in state ? state.highlightedRange : null;

  return (
    <div {...cellProps}>
      <Day
        {...buttonProps}
        ref={ref}
        hidden={isOutsideVisibleRange}
        data-today={isToday(date, state.timeZone) || undefined}
        data-selected={isSelected || undefined}
        data-week-start={column === 0 || undefined}
        data-week-end={column === 6 || undefined}
        data-range-start={!range || isSameDay(date, range.start) || undefined}
        data-range-end={!range || isSameDay(date, range.end) || undefined}
      >
        {formattedDate}
      </Day>
    </div>
  );
}

const Day = styled('div')`
  display: grid;
  place-items: center;
  height: 30px;
  color: ${p => p.theme.tokens.content.primary};
  font-size: ${p => p.theme.font.size.md};
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  user-select: none;
  border-radius: ${p => p.theme.radius.full};

  &[hidden] {
    visibility: hidden;
  }

  &:hover {
    background: ${p => p.theme.tokens.interactive.transparent.neutral.background.hover};
  }

  &[data-today] {
    color: ${p => p.theme.tokens.interactive.link.accent.rest};
    font-weight: ${p => p.theme.font.weight.sans.medium};
    border: 1px solid ${p => p.theme.tokens.border.accent.vibrant};
  }

  &[data-selected] {
    background: ${p => p.theme.tokens.background.accent.vibrant};
    color: ${p => p.theme.tokens.content.onVibrant.light};
    border-radius: 0;
  }

  /* The first and last day are fully rounded, weeks in between only slightly */
  &[data-selected][data-week-start] {
    border-top-left-radius: ${p => p.theme.radius.md};
    border-bottom-left-radius: ${p => p.theme.radius.md};
  }

  &[data-selected][data-week-end] {
    border-top-right-radius: ${p => p.theme.radius.md};
    border-bottom-right-radius: ${p => p.theme.radius.md};
  }

  &[data-selected][data-range-start] {
    border-top-left-radius: ${p => p.theme.radius.full};
    border-bottom-left-radius: ${p => p.theme.radius.full};
  }

  &[data-selected][data-range-end] {
    border-top-right-radius: ${p => p.theme.radius.full};
    border-bottom-right-radius: ${p => p.theme.radius.full};
  }

  &[aria-disabled] {
    background: none;
    color: ${p => p.theme.tokens.content.disabled};
    cursor: not-allowed;
  }

  &:focus {
    outline: none;
  }

  &:focus-visible {
    position: relative;
    ${p => p.theme.focusRing(`inset 0 0 0 2px ${p.theme.tokens.background.primary}`)}
  }
`;

const HeaderSelect = styled('select')`
  appearance: none;
  background: none;
  border: none;
  border-radius: ${p => p.theme.radius.md};
  color: ${p => p.theme.tokens.content.primary};
  cursor: pointer;
  font-size: ${p => p.theme.font.size.lg};
  padding: ${p => p.theme.space['2xs']} ${p => p.theme.space.md};
  text-align: center;

  &:hover {
    background: ${p => p.theme.tokens.interactive.transparent.neutral.background.hover};
  }

  &:focus-visible {
    ${p => p.theme.focusRing()}
  }
`;
