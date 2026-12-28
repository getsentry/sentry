import {Fragment, useMemo, useState} from 'react';
import {createPortal} from 'react-dom';
import styled from '@emotion/styled';
import {IconArrow} from '@sentry/icons/arrow';
import moment from 'moment-timezone';

import {Button} from '@sentry/scraps/button';
import {Checkbox} from '@sentry/scraps/checkbox';
import type {SelectOptionWithKey} from '@sentry/scraps/compactSelect';
import {Container, Flex, Grid} from '@sentry/scraps/layout';
import {Overlay} from '@sentry/scraps/overlay';

import {DatePicker, TimeField} from 'sentry/components/calendar';
import {useSearchQueryBuilderLayout} from 'sentry/components/searchQueryBuilder/context';
import type {CustomComboboxMenuProps} from 'sentry/components/searchQueryBuilder/tokens/combobox';
import {Token} from 'sentry/components/searchSyntax/parser';
import {t} from 'sentry/locale';
import {DEFAULT_DAY_START_TIME, getInternalDate} from 'sentry/utils/dates';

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

type TimeInputProps = {
  disabled: boolean;
  setTime: (newTime: string) => void;
  time: string;
};

const ISO_DATE_FORMAT = 'YYYY-MM-DD';

function createDateStringFromSelection({
  date = new Date(),
  time,
  utc,
}: {
  date?: Date;
  time?: string;
  utc?: boolean;
}) {
  const dateString = moment(date).local().format(ISO_DATE_FORMAT);

  if (!time) {
    return dateString;
  }

  const dateWithTimeString = `${dateString}T${time}`;

  if (utc) {
    return dateWithTimeString + 'Z';
  }

  return dateWithTimeString + moment().format('Z');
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

  // DatePicker needs a Date object, but if we pass it in as-is it may
  // display the wrong date due to timezone differences.
  const internalDate = useMemo<Date | undefined>(() => {
    if (!parsedToken) {
      return;
    }

    return getInternalDate(parsedToken.date, true);
  }, [parsedToken]);

  const time = parsedToken?.time;
  const utc = !parsedToken?.tz || parsedToken?.tz === 'Z' ? true : false;
  const hasTime = Boolean(parsedToken?.time);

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
                handleSelectDateTime(
                  createDateStringFromSelection({date: newDate, time, utc})
                )
              }
            />
            <ControlsWrapper>
              <CheckboxLabel>
                <Checkbox
                  checked={hasTime}
                  onChange={e => {
                    if (e.target.checked) {
                      handleSelectDateTime(
                        createDateStringFromSelection({
                          date: internalDate,
                          time: DEFAULT_DAY_START_TIME,
                          utc,
                        })
                      );
                    } else {
                      handleSelectDateTime(
                        createDateStringFromSelection({date: internalDate, utc: true})
                      );
                    }
                  }}
                />
                {t('Include time')}
              </CheckboxLabel>
              <Flex align="center" marginTop="md" gap="xl">
                <TimeInput
                  disabled={!hasTime}
                  time={time ?? DEFAULT_DAY_START_TIME}
                  setTime={newTime => {
                    handleSelectDateTime(
                      createDateStringFromSelection({
                        date: internalDate,
                        time: newTime,
                        utc,
                      })
                    );
                  }}
                />
                <UtcPickerLabel>
                  {t('UTC')}
                  <Checkbox
                    disabled={!hasTime}
                    onChange={e => {
                      handleSelectDateTime(
                        createDateStringFromSelection({
                          date: internalDate,
                          time,
                          utc: e.target.checked,
                        })
                      );
                    }}
                    checked={utc}
                  />
                </UtcPickerLabel>
              </Flex>
            </ControlsWrapper>
            <ButtonsFooter>
              <Grid flow="column" align="center" gap="md">
                <Button
                  size="xs"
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
              </Grid>
            </ButtonsFooter>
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
function TimeInput({disabled, time, setTime}: TimeInputProps) {
  const [draft, setDraft] = useState(time);
  const [previousTime, setPreviousTime] = useState(time);
  if (time !== previousTime) {
    setPreviousTime(time);
    setDraft(time);
  }

  return (
    <Container
      flex="1"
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
        disabled={disabled}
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
  min-width: 332px;
  cursor: default;
`;

const ControlsWrapper = styled('div')`
  padding: ${p => p.theme.space.lg} ${p => p.theme.space.xl};
  border-top: 1px solid ${p => p.theme.tokens.border.secondary};
`;

const UtcPickerLabel = styled('label')`
  color: ${p => p.theme.tokens.content.primary};
  white-space: nowrap;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  margin: 0;
  font-weight: ${p => p.theme.font.weight.sans.regular};
  user-select: none;
  gap: ${p => p.theme.space.md};
  cursor: pointer;

  &:has(:disabled) {
    cursor: not-allowed;
    color: ${p => p.theme.tokens.content.disabled};
  }
`;

const CheckboxLabel = styled('label')`
  display: inline-flex;
  align-items: center;
  margin: 0;
  gap: ${p => p.theme.space.md};
  font-weight: ${p => p.theme.font.weight.sans.regular};
  color: ${p => p.theme.tokens.content.primary};
  cursor: pointer;
`;

const ButtonsFooter = styled(ControlsWrapper)`
  display: flex;
  justify-content: flex-end;
`;
