import {useRef, useState} from 'react';
import styled from '@emotion/styled';
import {CalendarDate, isSameDay, isToday} from '@internationalized/date';
import {type AriaButtonProps, useButton} from '@react-aria/button';
import {useCalendarCell, useCalendarGrid} from '@react-aria/calendar';
import {useDateFormatter} from '@react-aria/i18n';
import type {CalendarState, RangeCalendarState} from '@react-stately/calendar';
import {IconChevron} from '@sentry/icons/chevron';

import {Button} from '@sentry/scraps/button';
import {CompactSelect, type SelectOption} from '@sentry/scraps/compactSelect';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

// Years to offer when the calendar has no min or max date
const YEARS_BEFORE_TODAY = 10;
const YEARS_AFTER_TODAY = 1;

const WEEK_COLUMNS = 'repeat(7, 1fr)';
const MENU_HEIGHT = 240;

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
    <Stack {...calendarProps} ref={ref} minWidth="304px" padding="lg" gap="md">
      <Flex align="center" justify="between">
        <Flex align="center">
          <MonthSelect state={state} />
          <YearSelect state={state} />
        </Flex>
        <Flex align="center">
          <PageButton {...prevButtonProps} direction="left" />
          <PageButton {...nextButtonProps} direction="right" />
        </Flex>
      </Flex>
      <Stack {...gridProps} gap="2xs">
        <Grid {...headerProps} columns={WEEK_COLUMNS} paddingBottom="xs">
          {weekDays.map(day => (
            <Text key={day} size="xs" variant="muted" align="center">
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
      size="xs"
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
      label={t('Month')}
      value={focusedMonth}
      onChange={month => state.setFocusedDate(state.focusedDate.set({month}))}
      options={Array.from({length: 12}, (_, i) => {
        const start = new CalendarDate(year, i + 1, 1);
        const end = start.add({months: 1}).subtract({days: 1});
        return {
          value: i + 1,
          label: formatter.format(start.toDate(state.timeZone)),
          disabled:
            (!!state.minValue && end.compare(state.minValue) < 0) ||
            (!!state.maxValue && start.compare(state.maxValue) > 0),
        };
      })}
    />
  );
}

function YearSelect({state}: {state: AnyCalendarState}) {
  const [currentYear] = useState(() => new Date().getFullYear());
  const {year: focusedYear} = state.focusedDate;
  // Paging or typing a date can go past the default years
  const firstYear =
    state.minValue?.year ?? Math.min(currentYear - YEARS_BEFORE_TODAY, focusedYear);
  const lastYear =
    state.maxValue?.year ?? Math.max(currentYear + YEARS_AFTER_TODAY, focusedYear);

  return (
    <HeaderSelect
      label={t('Year')}
      value={focusedYear}
      onChange={year => state.setFocusedDate(state.focusedDate.set({year}))}
      options={Array.from({length: lastYear - firstYear + 1}, (_, i) => ({
        value: firstYear + i,
        label: String(firstYear + i),
      }))}
    />
  );
}

interface HeaderSelectProps {
  label: string;
  onChange: (value: number) => void;
  options: Array<SelectOption<number> & {label: string}>;
  value: number;
}

function HeaderSelect({label, value, onChange, options}: HeaderSelectProps) {
  return (
    <CompactSelect
      size="xs"
      value={value}
      options={options}
      onChange={option => onChange(option.value)}
      // Keep the menu inside of the calendar, whose container can clip it
      maxMenuHeight={MENU_HEIGHT}
      trigger={triggerProps => (
        <OverlayTrigger.Button
          {...triggerProps}
          variant="transparent"
          aria-label={`${label}: ${options.find(option => option.value === value)?.label}`}
        />
      )}
    />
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

  const isInRange = !!range && isSelected;
  const isRangeStart = !!range && isSameDay(date, range.start);
  const isRangeEnd = !!range && isSameDay(date, range.end);

  return (
    <Cell
      {...cellProps}
      data-in-range={isInRange || undefined}
      data-round-start={isRangeStart || column === 0 || undefined}
      data-round-end={isRangeEnd || column === 6 || undefined}
    >
      <Day
        {...buttonProps}
        ref={ref}
        hidden={isOutsideVisibleRange}
        data-today={isToday(date, state.timeZone) || undefined}
        data-in-range={isInRange || undefined}
        data-selected={
          (isSelected && (!range || isRangeStart || isRangeEnd)) || undefined
        }
      >
        <DayNumber>{formattedDate}</DayNumber>
      </Day>
    </Cell>
  );
}

/**
 * Draws the band behind a range, so that it stays connected between days.
 */
const Cell = styled('div')`
  &[data-in-range] {
    background: ${p => p.theme.tokens.background.transparent.accent.muted};
  }

  &[data-round-start] {
    border-top-left-radius: ${p => p.theme.radius.md};
    border-bottom-left-radius: ${p => p.theme.radius.md};
  }

  &[data-round-end] {
    border-top-right-radius: ${p => p.theme.radius.md};
    border-bottom-right-radius: ${p => p.theme.radius.md};
  }
`;

/**
 * Always as wide as two digits, so that the ones line up in each column.
 */
const DayNumber = styled('span')`
  width: 2ch;
  font-family: ${p => p.theme.font.family.mono};
  text-align: right;
`;

const Day = styled('div')`
  position: relative;
  display: grid;
  place-items: center;
  aspect-ratio: 1;
  color: ${p => p.theme.tokens.content.primary};
  font-size: ${p => p.theme.font.size.md};
  cursor: pointer;
  user-select: none;
  border-radius: ${p => p.theme.radius.md};

  &[hidden] {
    visibility: hidden;
  }

  &:hover {
    background: ${p => p.theme.tokens.interactive.transparent.neutral.background.hover};
  }

  &[data-in-range] {
    color: ${p => p.theme.tokens.content.accent};

    &:hover {
      background: ${p => p.theme.tokens.interactive.transparent.accent.selected.background.hover};
    }
  }

  &[data-today] {
    color: ${p => p.theme.tokens.content.accent};
    font-weight: ${p => p.theme.font.weight.sans.medium};

    &::after {
      content: '';
      position: absolute;
      bottom: ${p => p.theme.space.xs};
      width: ${p => p.theme.space.xs};
      height: ${p => p.theme.space.xs};
      border-radius: ${p => p.theme.radius.full};
      background: currentColor;
    }
  }

  &[data-selected],
  &[data-selected]:hover {
    background: ${p => p.theme.tokens.interactive.chonky.embossed.accent.background};
    color: ${p => p.theme.tokens.interactive.chonky.embossed.accent.content};
    font-weight: ${p => p.theme.font.weight.sans.medium};
  }

  &[aria-disabled],
  &[aria-disabled]:hover {
    background: none;
    color: ${p => p.theme.tokens.content.disabled};
    cursor: not-allowed;
  }

  &:focus {
    outline: none;
  }

  &:focus-visible {
    z-index: 1;
    ${p => p.theme.focusRing()}
  }

  &[data-selected]:focus-visible {
    ${p => p.theme.focusRing(`inset 0 0 0 2px ${p.theme.tokens.background.primary}`)}
  }
`;
