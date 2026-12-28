import {Fragment, useMemo, useState} from 'react';
import {createPortal} from 'react-dom';
import styled from '@emotion/styled';
import {Temporal} from '@js-temporal/polyfill';
import {IconArrow} from '@sentry/icons/arrow';

import {Button} from '@sentry/scraps/button';
import type {SelectOptionWithKey} from '@sentry/scraps/compactSelect';
import {parseDate, useTimezone} from '@sentry/scraps/dateTime';
import {Container, Flex, Grid} from '@sentry/scraps/layout';
import {Overlay} from '@sentry/scraps/overlay';

import {DatePicker, TimeField, TimezoneControl} from 'sentry/components/calendar';
import {useSearchQueryBuilderLayout} from 'sentry/components/searchQueryBuilder/context';
import type {CustomComboboxMenuProps} from 'sentry/components/searchQueryBuilder/tokens/combobox';
import {Token} from 'sentry/components/searchSyntax/parser';
import {t} from 'sentry/locale';
import {formatIsoDateTime} from 'sentry/utils/dates';

import {parseFilterValueDate} from './parsers/date/parser';

interface SearchBarDatePickerProps extends CustomComboboxMenuProps<
  SelectOptionWithKey<string>
> {
  handleSelectDateTime: (value: string) => void;
  isOpen: boolean;
  /**
   * Whether a day matches everything that happened on it, so that it needs no time.
   */
  isWholeDay: boolean;
  dateString?: string;
  handleBack?: () => void;
  handleSave?: (value: string) => void;
}

type TimeInputProps = {setTime: (newTime: string) => void; time: string};

const DEFAULT_TIME = '00:00:00';

function getDay(date: Date, timezone: string) {
  return Temporal.Instant.fromEpochMilliseconds(date.getTime())
    .toZonedDateTimeISO(timezone)
    .toPlainDate();
}

/**
 * Formats what the pickers show, a calendar day and a time in `timezone`, as a filter
 * value.
 */
function createDateString(
  date: Temporal.PlainDate,
  time: string | undefined,
  timezone: string
) {
  return time
    ? formatIsoDateTime(date.toZonedDateTime({timeZone: timezone, plainTime: time}))
    : date.toString();
}

export function SpecificDatePicker({
  popoverRef,
  dateString,
  handleSelectDateTime,
  handleBack,
  handleSave,
  isOpen,
  isWholeDay,
  overlayProps,
}: SearchBarDatePickerProps) {
  const {menuPresentation, portalTarget} = useSearchQueryBuilderLayout();
  const parsedToken = useMemo(() => {
    if (!dateString) {
      return null;
    }

    const parsed = parseFilterValueDate(dateString);
    if (parsed?.type !== Token.VALUE_ISO_8601_DATE) {
      return null;
    }

    return parsed;
  }, [dateString]);

  const userTimezone = useTimezone();
  // A value that already has a time keeps it
  const includeTime = !isWholeDay || Boolean(parsedToken?.time);
  // The timezone for a new value, until it has a day to go with
  const [newValueUtc, setNewValueUtc] = useState(false);
  // Values without an offset are in UTC
  const valueUtc = parsedToken ? !parsedToken.tz || parsedToken.tz === 'Z' : newValueUtc;
  const utc = userTimezone === 'UTC' || valueUtc;
  const timezone = utc ? 'UTC' : userTimezone;

  // A value can have any offset, so convert it to the timezone that the picker shows.
  const value = useMemo(() => {
    if (!parsedToken) {
      return null;
    }
    const {date, time, tz} = parsedToken;
    return parseDate(`${date}T${time ?? DEFAULT_TIME}${tz ?? 'Z'}`, timezone);
  }, [parsedToken, timezone]);

  const [now] = useState(() => new Date());
  const day = value?.toPlainDate();
  const time = value?.toPlainTime().toString({smallestUnit: 'second'}) ?? DEFAULT_TIME;

  const handleChangeUtc = (newUtc: boolean) => {
    if (!value) {
      setNewValueUtc(newUtc);
      return;
    }
    handleSelectDateTime(
      formatIsoDateTime(value.withTimeZone(newUtc ? 'UTC' : userTimezone))
    );
  };

  const datePicker = (
    <StyledPositionWrapper {...overlayProps} visible={isOpen}>
      <SearchBarDatePickerOverlay
        data-test-id="specific-date-picker"
        data-date-picker
        ref={popoverRef}
        // Otherwise clicks will propagate to the grid and close the dropdown
        onClick={e => e.stopPropagation()}
        // Otherwise the grid moves focus out of the picker
        onKeyDown={e => {
          if (e.key === 'Tab') {
            e.stopPropagation();
          }
        }}
      >
        {isOpen ? (
          <Fragment>
            <DatePicker
              date={day}
              onChange={newDate =>
                handleSelectDateTime(
                  createDateString(newDate, includeTime ? time : undefined, timezone)
                )
              }
            />
            {includeTime && (
              <Grid
                columns="1fr max-content"
                gap="md"
                align="center"
                padding="lg"
                borderTopColor="secondary"
              >
                <TimeInput
                  time={time}
                  setTime={newTime =>
                    handleSelectDateTime(
                      createDateString(day ?? getDay(now, timezone), newTime, timezone)
                    )
                  }
                />
                <TimezoneControl
                  date={value ? new Date(value.epochMilliseconds) : now}
                  utc={utc}
                  onChange={handleChangeUtc}
                />
              </Grid>
            )}
            <Flex justify="end" gap="md" padding="md lg" borderTopColor="secondary">
              <Button
                size="xs"
                variant="transparent"
                icon={<IconArrow direction="left" />}
                onClick={handleBack}
              >
                {t('Back')}
              </Button>
              <Button
                size="xs"
                variant="primary"
                disabled={!dateString}
                onClick={() => {
                  handleSave?.(dateString!);
                }}
              >
                {t('Save')}
              </Button>
            </Flex>
          </Fragment>
        ) : null}
      </SearchBarDatePickerOverlay>
    </StyledPositionWrapper>
  );

  return menuPresentation === 'panel' && portalTarget
    ? createPortal(datePicker, portalTarget)
    : datePicker;
}

/**
 * This component keeps track of its own state because updates bring focus
 * back to the search bar. We make sure to keep focus within the input
 * until the user is done making changes.
 */
function TimeInput({time, setTime}: TimeInputProps) {
  const [draft, setDraft] = useState(time);
  const [previousTime, setPreviousTime] = useState(time);
  if (time !== previousTime) {
    setPreviousTime(time);
    setDraft(time);
  }

  return (
    <Container
      // The time segments stop this event from bubbling
      onKeyDownCapture={e => {
        if (e.key === 'Enter') {
          setTime(draft);
        }
      }}
      onKeyDown={e => e.stopPropagation()}
    >
      <TimeField
        aria-label={t('Time')}
        size="sm"
        withSeconds
        value={draft}
        onChange={setDraft}
        onBlur={() => {
          if (draft !== time) {
            setTime(draft);
          }
        }}
      />
    </Container>
  );
}

const StyledPositionWrapper = styled('div')<{visible?: boolean}>`
  display: ${p => (p.visible ? 'block' : 'none')};
  z-index: ${p => p.theme.zIndex.tooltip};
`;

const SearchBarDatePickerOverlay = styled(Overlay)`
  cursor: default;
`;
