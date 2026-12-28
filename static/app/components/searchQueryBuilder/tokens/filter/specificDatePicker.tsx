import {Fragment, useMemo, useState} from 'react';
import {createPortal} from 'react-dom';
import styled from '@emotion/styled';
import {IconArrow} from '@sentry/icons/arrow';
import moment from 'moment-timezone';

import {Button} from '@sentry/scraps/button';
import {Checkbox} from '@sentry/scraps/checkbox';
import type {SelectOptionWithKey} from '@sentry/scraps/compactSelect';
import {useTimezone} from '@sentry/scraps/dateTime';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Overlay} from '@sentry/scraps/overlay';

import {DatePicker, TimeField, TimezoneControl} from 'sentry/components/calendar';
import {useSearchQueryBuilderLayout} from 'sentry/components/searchQueryBuilder/context';
import type {CustomComboboxMenuProps} from 'sentry/components/searchQueryBuilder/tokens/combobox';
import {Token} from 'sentry/components/searchSyntax/parser';
import {t} from 'sentry/locale';
import {DEFAULT_DAY_START_TIME} from 'sentry/utils/dates';

import {parseFilterValueDate} from './parsers/date/parser';

interface SearchBarDatePickerProps extends CustomComboboxMenuProps<
  SelectOptionWithKey<string>
> {
  handleSelectDateTime: (value: string) => void;
  isOpen: boolean;
  dateString?: string;
  handleBack?: () => void;
  handleSave?: (value: string) => void;
}

type TimeInputProps = {setTime: (newTime: string) => void; time: string};

const ISO_DATE_FORMAT = 'YYYY-MM-DD';

/**
 * Formats what the pickers show, a calendar day and a time in `timezone`, as a filter
 * value.
 */
function createDateString(date: Date, time: string | undefined, timezone: string) {
  // The pickers use days in the system timezone, so don't format with the user's timezone
  const day = moment(date).local().format(ISO_DATE_FORMAT);
  return time ? formatMoment(moment.tz(`${day}T${time}`, timezone), timezone) : day;
}

function formatMoment(value: moment.Moment, timezone: string) {
  return value.format(`${ISO_DATE_FORMAT}THH:mm:ss${timezone === 'UTC' ? '[Z]' : 'Z'}`);
}

export function SpecificDatePicker({
  popoverRef,
  dateString,
  handleSelectDateTime,
  handleBack,
  handleSave,
  isOpen,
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
  const hasTime = Boolean(parsedToken?.time);
  const utc = !parsedToken?.tz || parsedToken.tz === 'Z' || userTimezone === 'UTC';
  const timezone = utc ? 'UTC' : userTimezone;

  // A value can have any offset, so convert it to the timezone that the picker shows.
  // Days without a time don't depend on a timezone.
  const value = useMemo(() => {
    if (!parsedToken) {
      return null;
    }
    const {date, time, tz} = parsedToken;
    return time
      ? moment.utc(`${date}T${time}${tz ?? 'Z'}`).tz(timezone)
      : moment.utc(date);
  }, [parsedToken, timezone]);

  // DatePicker needs a Date object, but if we pass it in as-is it may
  // display the wrong date due to timezone differences.
  const internalDate = useMemo(
    () => (value ? new Date(value.year(), value.month(), value.date()) : undefined),
    [value]
  );
  const [now] = useState(() => new Date());
  const time = hasTime ? value?.format('HH:mm:ss') : undefined;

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
              date={internalDate}
              onChange={newDate =>
                handleSelectDateTime(createDateString(newDate, time, timezone))
              }
            />
            <Stack gap="md" padding="lg" borderTopColor="secondary">
              <CheckboxLabel>
                <Checkbox
                  checked={hasTime}
                  onChange={e =>
                    handleSelectDateTime(
                      createDateString(
                        internalDate ?? now,
                        e.target.checked ? DEFAULT_DAY_START_TIME : undefined,
                        timezone
                      )
                    )
                  }
                />
                {t('Include time')}
              </CheckboxLabel>
              {hasTime && (
                <Fragment>
                  <TimeInput
                    time={time ?? DEFAULT_DAY_START_TIME}
                    setTime={newTime =>
                      handleSelectDateTime(
                        createDateString(internalDate ?? now, newTime, timezone)
                      )
                    }
                  />
                  <TimezoneControl
                    date={value?.toDate() ?? now}
                    utc={utc}
                    onChange={newUtc => {
                      const newTimezone = newUtc ? 'UTC' : userTimezone;
                      handleSelectDateTime(
                        formatMoment(moment(value).tz(newTimezone), newTimezone)
                      );
                    }}
                  />
                </Fragment>
              )}
            </Stack>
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

const CheckboxLabel = styled('label')`
  display: inline-flex;
  align-items: center;
  margin: 0;
  gap: ${p => p.theme.space.md};
  font-weight: ${p => p.theme.font.weight.sans.regular};
  font-size: ${p => p.theme.font.size.sm};
  color: ${p => p.theme.tokens.content.primary};
  cursor: pointer;
`;
