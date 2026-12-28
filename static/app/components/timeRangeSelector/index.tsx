import {Fragment, useCallback, useState} from 'react';
import * as React from 'react';
import {useMatches} from 'react-router';
import styled from '@emotion/styled';
import type {Temporal} from '@js-temporal/polyfill';
import {mergeProps} from '@react-aria/utils';
import {IconArrow} from '@sentry/icons/arrow';

import {Button} from '@sentry/scraps/button';
import type {SelectOption, SingleSelectProps} from '@sentry/scraps/compactSelect';
import {CompactSelect, MenuComponents} from '@sentry/scraps/compactSelect';
import {useTimezone} from '@sentry/scraps/dateTime';
import {Flex, Container} from '@sentry/scraps/layout';
import {OverlayTrigger, type TriggerProps} from '@sentry/scraps/overlayTrigger';

import {TimezoneControl} from 'sentry/components/calendar';
import {OverrideOrDefault} from 'sentry/components/overrideOrDefault';
import {DEFAULT_RELATIVE_PERIODS, DEFAULT_STATS_PERIOD} from 'sentry/constants';
import {t} from 'sentry/locale';
import type {DateString} from 'sentry/types/core';
import {trackAnalytics} from 'sentry/utils/analytics';
import {parsePeriodToHours} from 'sentry/utils/duration/parsePeriodToHours';
import {HOUR} from 'sentry/utils/formatters';
import {getRouteStringFromRoutes} from 'sentry/utils/getRouteStringFromRoutes';
import {useDefaultMaxPickableDays} from 'sentry/utils/useMaxPickableDays';
import {useOrganization} from 'sentry/utils/useOrganization';

import {DateRange} from './dateRange';
import {SelectorItems} from './selectorItems';
import type {TimeRangeItem} from './types';
import {
  getAbsoluteSummary,
  getDateRangeError,
  parsePageFilterDate,
  getArbitraryRelativePeriod,
  getSortedRelativePeriods,
  timeRangeAutoCompleteFilter,
} from './utils';

const ABSOLUTE_OPTION_VALUE = 'absolute';

const DateRangeHook = OverrideOrDefault({
  overrideName: 'component:header-date-range',
  defaultComponent: DateRange,
});

const SelectorItemsHook = OverrideOrDefault({
  overrideName: 'component:header-selector-items',
  defaultComponent: SelectorItems,
});

export type ChangeData = {
  relative: string | null;
  end?: Date;
  start?: Date;
  utc?: boolean | null;
};

/**
 * The range while it's being edited, as the date and time that the pickers show.
 */
type InternalValue = {
  relative: string | null;
  utc: boolean;
  end?: Temporal.PlainDateTime;
  start?: Temporal.PlainDateTime;
};

export interface TimeRangeSelectorProps extends Omit<
  SingleSelectProps<string>,
  | 'multiple'
  | 'search'
  | 'options'
  | 'hideOptions'
  | 'value'
  | 'clearable'
  | 'onChange'
  | 'onInteractOutside'
  | 'closeOnSelect'
  | 'onKeyDown'
  | 'trigger'
  | 'menuHeaderTrailingItems'
> {
  /**
   * Set an optional default value to prefill absolute date with
   */
  defaultAbsolute?: {end?: Date; start?: Date};
  /**
   * When the default period is selected, it is visually dimmed and makes the selector
   * unclearable.
   */
  defaultPeriod?: string;
  /**
   * Forces the user to select from the set of defined relative options
   */
  disallowArbitraryRelativeRanges?: boolean;
  /**
   * End date value for absolute date selector
   */
  end?: DateString;
  /**
   * The largest date range (ie. end date - start date) allowed
   */
  maxDateRange?: number;
  /**
   * The maximum number of days in the past you can pick
   */
  maxPickableDays?: number;
  /**
   * Message to show in the menu footer
   */
  menuFooterMessage?: React.ReactNode;
  onChange?: (data: ChangeData) => void;
  /**
   * Called when the search input's value changes.
   */
  onSearch?: (value: string) => void;
  /**
   * Relative date value
   */
  relative?: string | null;
  /**
   * Override defaults. Accepts a function where defaultRelativeOptions =
   * DEFAULT_RELATIVE_PERIODS, and arbitraryRelativeOptions contains the custom
   * user-created periods (via the search box).
   */
  relativeOptions?:
    | Record<string, React.ReactNode>
    | ((props: {
        arbitraryOptions: Record<string, React.ReactNode>;
        defaultOptions: Record<string, React.ReactNode>;
      }) => Record<string, React.ReactNode>);
  /**
   * Placeholder text for the search input.
   */
  searchPlaceholder?: string;
  /**
   * Show absolute date selectors
   */
  showAbsolute?: boolean;
  /**
   * Show relative date selectors
   */
  showRelative?: boolean;
  /**
   * Start date value for absolute date selector
   */
  start?: DateString;
  trigger?: (props: TriggerProps, isOpen: boolean) => React.ReactNode;
  /**
   * Default initial value for using UTC
   */
  utc?: boolean | null;
}

function toPlainDateTime(date: DateString | undefined, timezone: string) {
  const zonedDate = date ? parsePageFilterDate(date, timezone) : null;
  // The pickers have no fractions of a second
  return zonedDate
    ?.toPlainDateTime()
    .round({smallestUnit: 'second', roundingMode: 'trunc'});
}

function toDate(date: Temporal.PlainDateTime | undefined, timezone: string) {
  return date && new Date(date.toZonedDateTime(timezone).epochMilliseconds);
}

export function TimeRangeSelector({
  start,
  end,
  utc,
  relative,
  relativeOptions,
  onChange,
  onSearch,
  onClose,
  searchPlaceholder,
  showAbsolute = true,
  showRelative = true,
  defaultAbsolute,
  defaultPeriod = DEFAULT_STATS_PERIOD,
  maxPickableDays,
  maxDateRange,
  disallowArbitraryRelativeRanges = false,
  trigger,
  menuWidth,
  menuBody,
  menuFooter,
  menuFooterMessage,
  ...selectProps
}: TimeRangeSelectorProps) {
  const matches = useMatches();
  const organization = useOrganization({allowNull: true});

  const defaultMaxPickableDays = useDefaultMaxPickableDays();
  maxPickableDays = maxPickableDays ?? defaultMaxPickableDays;

  const [search, setSearch] = useState('');
  const [hasChanges, setHasChanges] = useState(false);
  const [showAbsoluteSelector, setShowAbsoluteSelector] = useState(!showRelative);

  const userTimezone = useTimezone();
  const getTimezone = (isUtc: boolean) => (isUtc ? 'UTC' : userTimezone);

  const [internalValue, setInternalValue] = useState<InternalValue>(() => {
    const internalUtc = utc ?? userTimezone === 'UTC';

    return {
      start: toPlainDateTime(start, getTimezone(internalUtc)),
      end: toPlainDateTime(end, getTimezone(internalUtc)),
      utc: internalUtc,
      relative: relative ?? null,
    };
  });
  const timezone = getTimezone(internalValue.utc);

  const hasDateRangeErrors = !!getDateRangeError(internalValue.start, internalValue.end, {
    maxDateRange,
    timezone,
  });

  const getOptions = useCallback(
    (items: TimeRangeItem[]): Array<SelectOption<string>> => {
      const makeOption = (item: TimeRangeItem): SelectOption<string> => {
        if (item.value === 'absolute') {
          return {
            value: item.value,
            label: item.label,
            details:
              start && end ? (
                <AbsoluteSummary>{getAbsoluteSummary(start, end, utc)}</AbsoluteSummary>
              ) : null,
            trailingItems: ({isFocused, isSelected}) => (
              <IconArrow
                direction="right"
                size="xs"
                variant={isFocused || isSelected ? undefined : 'muted'}
              />
            ),
            textValue: item.textValue,
          };
        }

        return {value: item.value, label: item.label, textValue: item.textValue};
      };

      // Return the default options if there's nothing in search
      if (!search) {
        return items.map(makeOption);
      }

      const filteredItems = disallowArbitraryRelativeRanges
        ? items.filter(i => i.textValue?.includes(search))
        : // If arbitrary relative ranges are allowed, then generate a list of them based
          // on the search query
          timeRangeAutoCompleteFilter(items, search, {
            maxDays: maxPickableDays,
            maxDateRange,
          });

      return filteredItems.map(makeOption);
    },
    [
      start,
      end,
      utc,
      search,
      maxPickableDays,
      maxDateRange,
      disallowArbitraryRelativeRanges,
    ]
  );

  const commitChanges = useCallback(() => {
    if (showRelative) {
      setShowAbsoluteSelector(false);
    }
    setSearch('');

    if (!hasChanges) {
      return;
    }

    setHasChanges(false);
    if (hasDateRangeErrors) {
      return;
    }

    onChange?.({
      ...internalValue,
      start: toDate(internalValue.start, timezone),
      end: toDate(internalValue.end, timezone),
    });
  }, [showRelative, onChange, internalValue, timezone, hasChanges, hasDateRangeErrors]);

  const handleChange = (option: SelectOption<string>) => {
    // The absolute option was selected -> open absolute selector
    if (option.value === ABSOLUTE_OPTION_VALUE) {
      setInternalValue(current => {
        const now = Date.now();
        const periodHours = parsePeriodToHours(
          relative || defaultPeriod || DEFAULT_STATS_PERIOD
        );
        const defaultStart = defaultAbsolute?.start ?? new Date(now - periodHours * HOUR);
        const defaultEnd = defaultAbsolute?.end ?? new Date(now);
        return {
          ...current,
          // Update default values for absolute selector
          start: toPlainDateTime(start ?? defaultStart, timezone),
          end: toPlainDateTime(end ?? defaultEnd, timezone),
        };
      });
      setShowAbsoluteSelector(true);
      return;
    }

    setInternalValue(current => ({...current, relative: option.value}));
    onChange?.({relative: option.value, start: undefined, end: undefined});
  };

  const handleChangeUtc = (newUtc: boolean) => {
    trackAnalytics('dateselector.utc_changed', {
      utc: newUtc,
      path: getRouteStringFromRoutes({matches}),
      organization,
    });

    // Show the same moments in the other timezone
    const convert = (date?: Temporal.PlainDateTime) =>
      date?.toZonedDateTime(timezone).withTimeZone(getTimezone(newUtc)).toPlainDateTime();
    setInternalValue({
      relative: null,
      start: convert(internalValue.start),
      end: convert(internalValue.end),
      utc: newUtc,
    });
    setHasChanges(true);
  };

  const arbitraryRelativePeriods = getArbitraryRelativePeriod(relative);

  const restrictedDefaultPeriods = Object.fromEntries(
    Object.entries(DEFAULT_RELATIVE_PERIODS).filter(
      ([period]) => parsePeriodToHours(period) <= maxPickableDays * 24
    )
  );

  const defaultRelativePeriods = {
    ...restrictedDefaultPeriods,
    ...arbitraryRelativePeriods,
  };
  return (
    <SelectorItemsHook
      shouldShowAbsolute={showAbsolute}
      shouldShowRelative={showRelative}
      relativePeriods={getSortedRelativePeriods(
        typeof relativeOptions === 'function'
          ? relativeOptions({
              defaultOptions: DEFAULT_RELATIVE_PERIODS,
              arbitraryOptions: arbitraryRelativePeriods,
            })
          : (relativeOptions ?? defaultRelativePeriods)
      )}
      handleSelectRelative={value => handleChange({value})}
    >
      {items => (
        <CompactSelect
          {...selectProps}
          search={
            showAbsoluteSelector
              ? undefined
              : {
                  filter: false,
                  onChange: s => {
                    onSearch?.(s);
                    setSearch(s);
                  },
                  placeholder:
                    (searchPlaceholder ?? disallowArbitraryRelativeRanges)
                      ? (searchPlaceholder ?? t('Search…'))
                      : t('Custom range: 2h, 4d, 8w…'),
                }
          }
          options={getOptions(items)}
          hideOptions={showAbsoluteSelector}
          value={start && end ? ABSOLUTE_OPTION_VALUE : (relative ?? '')}
          onChange={option => {
            const item = items.find(i => i.value === option.value);
            if (item?.onSelect) {
              item.onSelect();
            } else {
              handleChange(option);
            }
          }}
          // Keep menu open when clicking on absolute range option
          closeOnSelect={opt => opt.value !== ABSOLUTE_OPTION_VALUE}
          onClose={() => {
            onClose?.();
            setHasChanges(false);
            setSearch('');
          }}
          onInteractOutside={commitChanges}
          onKeyDown={e => e.key === 'Escape' && commitChanges()}
          trigger={(triggerProps, isOpen) => {
            const relativeSummary = items.some(item => item.value === relative)
              ? relative?.toUpperCase()
              : t('Invalid Period');
            const defaultLabel =
              start && end ? getAbsoluteSummary(start, end, utc) : relativeSummary;

            const mergedProps = mergeProps(triggerProps, {
              'data-test-id': 'page-filter-timerange-selector',
              children: defaultLabel,
            });

            return trigger ? (
              trigger(mergedProps, isOpen)
            ) : (
              <TimeRangeSelectTrigger {...mergedProps} />
            );
          }}
          menuHeaderTrailingItems={
            showAbsoluteSelector && (
              <TimezoneControl
                date={toDate(internalValue.start, timezone) ?? new Date()}
                utc={internalValue.utc}
                onChange={handleChangeUtc}
              />
            )
          }
          menuWidth={showAbsoluteSelector ? undefined : (menuWidth ?? '16rem')}
          menuBody={
            (showAbsoluteSelector || menuBody) && (
              <Fragment>
                {!showAbsoluteSelector && (menuBody as React.ReactNode)}
                {showAbsoluteSelector && (
                  <Container overflow="auto">
                    <StyledDateRangeHook
                      start={internalValue.start ?? null}
                      end={internalValue.end ?? null}
                      utc={internalValue.utc}
                      organization={organization ?? undefined}
                      onChange={val => {
                        setInternalValue(cur => ({
                          ...cur,
                          relative: null,
                          start: val.start,
                          end: val.end,
                        }));
                        setHasChanges(true);
                      }}
                      maxPickableDays={maxPickableDays}
                      maxDateRange={maxDateRange}
                    />
                  </Container>
                )}
              </Fragment>
            )
          }
          menuFooter={
            menuFooter || menuFooterMessage || showAbsoluteSelector
              ? () => (
                  <Fragment>
                    {menuFooterMessage && (
                      <FooterMessage>{menuFooterMessage}</FooterMessage>
                    )}
                    <FooterWrap>
                      <FooterInnerWrap>{menuFooter as React.ReactNode}</FooterInnerWrap>
                      {showAbsoluteSelector && (
                        <Flex gap="md" justify="end">
                          {showRelative && (
                            <Button
                              size="xs"
                              variant="transparent"
                              icon={<IconArrow direction="left" />}
                              onClick={() => setShowAbsoluteSelector(false)}
                            >
                              {t('Back')}
                            </Button>
                          )}
                          <MenuComponents.ApplyButton
                            disabled={!hasChanges || hasDateRangeErrors}
                            onClick={commitChanges}
                          />
                        </Flex>
                      )}
                    </FooterWrap>
                  </Fragment>
                )
              : null
          }
        />
      )}
    </SelectorItemsHook>
  );
}

export function TimeRangeSelectTrigger(props: TriggerProps) {
  return (
    <OverlayTrigger.Button {...props}>
      <Container as="span" minWidth="0" position="relative">
        <TriggerLabel>{props.children}</TriggerLabel>
      </Container>
    </OverlayTrigger.Button>
  );
}

const TriggerLabel = styled('span')`
  display: block;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  width: auto;
`;

const AbsoluteSummary = styled('span')`
  time {
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
`;

const StyledDateRangeHook = styled(DateRangeHook)`
  border: none;
`;

const FooterMessage = styled('p')`
  padding: ${p => p.theme.space.sm} ${p => p.theme.space.md};
  margin: ${p => p.theme.space.xs} 0;
  border-radius: ${p => p.theme.radius.md};
  border: solid 1px ${p => p.theme.colors.yellow200};
  background: ${p => p.theme.colors.yellow100};
  color: ${p => p.theme.tokens.content.primary};
  font-size: ${p => p.theme.font.size.sm};
`;

const FooterWrap = styled('div')`
  display: grid;
  grid-auto-flow: column;
  gap: ${p => p.theme.space.xl};

  /* If there's FooterMessage above */
  &:not(:first-child) {
    margin-top: ${p => p.theme.space.md};
  }
`;

const FooterInnerWrap = styled('div')`
  grid-row: -1;
  display: grid;
  grid-auto-flow: column;
  gap: ${p => p.theme.space.md};

  &:empty {
    display: none;
  }

  &:last-of-type {
    justify-self: end;
    justify-items: end;
  }
  &:first-of-type,
  &:only-child {
    justify-self: start;
    justify-items: start;
  }
`;
