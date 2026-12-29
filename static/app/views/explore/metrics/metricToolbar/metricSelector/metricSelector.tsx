import {
  Fragment,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {createPortal} from 'react-dom';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {useComboBox} from '@react-aria/combobox';
import {FocusScope} from '@react-aria/focus';
import {useKeyboard} from '@react-aria/interactions';
import {mergeProps} from '@react-aria/utils';
import {Item} from '@react-stately/collections';
import {useComboBoxState} from '@react-stately/combobox';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconRefresh} from '@sentry/icons/refresh';
import {IconSearch} from '@sentry/icons/search';
import {useDebouncedValue} from '@tanstack/react-pacer';

import {Tag} from '@sentry/scraps/badge';
import {LeadWrap, ListWrap} from '@sentry/scraps/compactSelect';
import {InputGroup} from '@sentry/scraps/input';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {ListItem} from '@sentry/scraps/menu';
import {Overlay, PositionWrapper} from '@sentry/scraps/overlay';
import type {OverlayPlacement} from '@sentry/scraps/overlayPositioning';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';
import {useOverlay} from '@sentry/scraps/useOverlay';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {useVirtualRows} from 'sentry/components/tables/useVirtualRows';
import {DEFAULT_DEBOUNCE_DURATION} from 'sentry/constants';
import {t, tct} from 'sentry/locale';
import type {PageFilterDatetime} from 'sentry/types/core';
import {usePrevious} from 'sentry/utils/usePrevious';
import {
  NoRecentDataTag,
  FREEFORM_METRIC_TYPES,
  FREEFORM_METRIC_UNITS,
  FreeformName,
  FreeformOptionLabel,
  FreeformTypeDescription,
  getFreeformName,
  INVALID_FREEFORM_METRIC_NAME_MESSAGE,
  isValidFreeformMetricName,
} from 'sentry/views/explore/components/freeform';
import {useMetricOptions} from 'sentry/views/explore/hooks/useMetricOptions';
import {NONE_UNIT} from 'sentry/views/explore/metrics/constants';
import type {TraceMetric} from 'sentry/views/explore/metrics/metricQuery';
import {MetricTypeBadge} from 'sentry/views/explore/metrics/metricToolbar/metricOptionLabel';
import {
  isTraceMetricTypeValue,
  TraceMetricKnownFieldKey,
  type TraceMetricTypeValue,
} from 'sentry/views/explore/metrics/types';
import {
  hasDisplayMetricUnit,
  makeMetricSelectValue,
} from 'sentry/views/explore/metrics/utils';
import {
  isVirtualTraceMetricName,
  type VirtualTraceMetric,
} from 'sentry/views/explore/metrics/virtualMetrics';

import {MetricDetailPanel} from './metricDetailPanel';
import {MetricListBoxOption} from './metricListBoxOption';
import {
  isMetricSelectorOption,
  type MetricSelectorItem,
  type MetricSelectorOption,
} from './types';

const METRIC_SELECTOR_OPTION_HEIGHT = 42;
const METRIC_SELECTOR_DROPDOWN_MAX_HEIGHT = 400;
const METRIC_SELECTOR_DROPDOWN_MIN_HEIGHT = 0;
const FIELD_OPTION_VALUE = '__field__';
const FREEFORM_OPTION_VALUE = '__freeform__';
const FREEFORM_RECREATE_OPTION_VALUE = '__freeform_recreate__';
const FREEFORM_METRIC_TYPE_OPTION_PREFIX = '__freeform_metric_type__:';
const FREEFORM_METRIC_UNIT_OPTION_PREFIX = '__freeform_metric_unit__:';
// Keeps the overlay on the side it opened on (see `freeformPlacement`).
const NO_FLIP = {mainAxis: false};
// The widest window Snuba serves at full fidelity (EAP_FULL_FIDELITY_QUERY_DAYS);
// older data is downsampled, so a rarely sent metric could be missed there.
const METRIC_EXISTS_LOOKBACK: PageFilterDatetime = {
  period: '30d',
  start: null,
  end: null,
  utc: null,
};

// a missing unit or '-' is sent as `none`, and `none` matches metrics without a unit.
function toQueryUnit(unit: string | null | undefined): string {
  return unit && unit !== '-' ? unit : NONE_UNIT;
}

function maybePortal(element: React.ReactElement, portal?: boolean) {
  return portal ? createPortal(element, document.body) : element;
}

function nextFrameCallback(cb: () => void) {
  if ('requestAnimationFrame' in window) {
    window.requestAnimationFrame(() => cb());
  } else {
    setTimeout(() => {
      cb();
    }, 1);
  }
}

function MetricOptionTrailingItems({
  metricType,
  metricUnit,
}: {
  metricType: TraceMetricTypeValue;
  metricUnit?: string;
}) {
  return (
    <Fragment>
      <MetricTypeBadge metricType={metricType} />
      {hasDisplayMetricUnit(metricUnit) ? (
        <Tag variant="promotion">{metricUnit}</Tag>
      ) : null}
    </Fragment>
  );
}

export function MetricSelector({
  traceMetric,
  onChange,
  projectIds,
  environments,
  usePortal,
  fieldOption,
  getDisabledOptionReason,
  skipDefaultOption,
  virtualMetrics,
  allowFreeformMetric,
}: {
  onChange: (traceMetric: TraceMetric) => void;
  traceMetric: TraceMetric;
  allowFreeformMetric?: boolean;
  environments?: string[];
  // A field option is a special option that is injected and used to select a field from the dataset.
  fieldOption?: {isSelected: boolean; onSelect: () => void; disabledReason?: string};
  // Returns a tooltip explaining why a metric option should be disabled, or
  // undefined to leave it enabled. Lets callers constrain the selectable
  // metrics to those their context supports (e.g. only distributions for heat
  // maps). Omitting it leaves every option enabled.
  getDisabledOptionReason?: (option: MetricSelectorOption) => string | undefined;
  projectIds?: number[];
  // Returns true for options that should not be picked as the default metric
  // for an empty slot. They stay selectable in the list.
  skipDefaultOption?: (option: MetricSelectorOption) => boolean;
  usePortal?: boolean;
  // Attributes offered as metrics of their own. Each is listed whenever its
  // stored metric is.
  virtualMetrics?: VirtualTraceMetric[];
}) {
  const theme = useTheme();
  const triggerId = useId();

  const searchRef = useRef<HTMLInputElement>(null);
  const listElementRef = useRef<HTMLUListElement>(null);
  const scrollElementRef = useRef<HTMLDivElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const sidePanelRef = useRef<HTMLDivElement>(null);

  const [searchInputValue, setSearchInputValue] = useState('');
  // Filters the type and unit steps, and is reset when the user goes back to the search step
  const [stepSearchValue, setStepSearchValue] = useState('');
  const [sidePanelAnchorOffset, setSidePanelAnchorOffset] = useState<number | null>(null);
  const [debouncedSearch] = useDebouncedValue(searchInputValue, {
    wait: DEFAULT_DEBOUNCE_DURATION,
  });
  const [pendingFreeformName, setPendingFreeformName] = useState<string | null>(null);
  const [pendingFreeformType, setPendingFreeformType] =
    useState<TraceMetricTypeValue | null>(null);
  // To prevent the type and unit selector from jumping around when overlay flips
  const [freeformPlacement, setFreeformPlacement] = useState<OverlayPlacement | null>(
    null
  );
  const lockedPlacement = pendingFreeformName ? freeformPlacement : null;

  const {data: metricOptionsData, isFetching} = useMetricOptions({
    search: debouncedSearch,
    projectIds,
    environments,
    enabled: !pendingFreeformName,
  });

  const selectedVirtualMetric = virtualMetrics?.find(
    virtual => virtual.name === traceMetric.name && virtual.type === traceMetric.type
  );
  // A virtual metric has no data under its own name, so stored metric is used
  const selectedStoredMetric = selectedVirtualMetric?.source ?? traceMetric;

  // Looked up by exact name over the retention window, separately from the
  // search results, so the "No recent data" state doesn't depend on what's typed or
  // on the widget's time range.
  const {data: selectedMetricData} = useMetricOptions({
    exactName: selectedStoredMetric.name,
    projectIds,
    environments,
    datetime: METRIC_EXISTS_LOOKBACK,
    enabled: Boolean(allowFreeformMetric && traceMetric.name),
  });
  const hasNoRecentData =
    Boolean(allowFreeformMetric && traceMetric.name) &&
    selectedMetricData !== undefined &&
    !selectedMetricData.data?.some(
      row =>
        row[TraceMetricKnownFieldKey.METRIC_NAME] === selectedStoredMetric.name &&
        row[TraceMetricKnownFieldKey.METRIC_TYPE] === selectedStoredMetric.type &&
        toQueryUnit(row[TraceMetricKnownFieldKey.METRIC_UNIT]) ===
          toQueryUnit(selectedStoredMetric.unit)
    );

  // The search results match substrings and are capped, so they can miss an
  // existing metric with exactly the typed name.
  const freeformCandidate = debouncedSearch.trim();
  // Don't offer a virtual metric as freeform choice
  const isTypedVirtualMetric = Boolean(
    freeformCandidate && isVirtualTraceMetricName(freeformCandidate)
  );
  const {data: exactNameData, isFetching: isFetchingExactName} = useMetricOptions({
    exactName: freeformCandidate,
    exactNameIgnoresCase: true,
    projectIds,
    environments,
    datetime: METRIC_EXISTS_LOOKBACK,
    enabled: Boolean(
      allowFreeformMetric &&
      freeformCandidate &&
      !isTypedVirtualMetric &&
      !pendingFreeformName
    ),
  });
  const typedNameExists =
    isTypedVirtualMetric ||
    exactNameData === undefined ||
    Boolean(
      exactNameData.data?.some(
        row =>
          row[TraceMetricKnownFieldKey.METRIC_NAME].toLowerCase() ===
          freeformCandidate.toLowerCase()
      )
    );

  const traceMetricDisplayUnit =
    traceMetric.unit && traceMetric.unit !== '-' ? traceMetric.unit : NONE_UNIT;
  const traceMetricSelectValue = makeMetricSelectValue({
    name: traceMetric.name,
    type: traceMetric.type,
    unit: traceMetricDisplayUnit,
  });
  const traceMetricType = isTraceMetricTypeValue(traceMetric.type)
    ? traceMetric.type
    : null;

  // Build an option object from the currently selected trace metric so it
  // can be shown in the list even if the API response hasn't loaded yet or
  // doesn't include it (e.g. it was filtered out by search).
  const optionFromTraceMetric: MetricSelectorOption | null = useMemo(() => {
    if (!traceMetricType) {
      return null;
    }

    return {
      kind: 'metric',
      label: traceMetric.name,
      value: traceMetricSelectValue,
      metricType: traceMetricType,
      metricUnit: traceMetric.unit,
      metricName: traceMetric.name,
      sourceMetric: selectedVirtualMetric?.source,
      trailingItems: () => (
        <MetricOptionTrailingItems
          metricType={traceMetricType}
          metricUnit={traceMetricDisplayUnit}
        />
      ),
    };
  }, [
    traceMetricSelectValue,
    traceMetric.name,
    traceMetricType,
    traceMetric.unit,
    traceMetricDisplayUnit,
    selectedVirtualMetric,
  ]);

  // Always show the selected metric at the top of the list so it's easy to
  // find when the dropdown is reopened. Filter it out of the API results to
  // avoid duplication.
  const metricOptions = useMemo((): MetricSelectorItem[] => {
    const seenValues = new Set<string>();
    // Rows found only by the exact-name lookup are listed too, so a metric that's
    // missing from the capped search results can still be picked. Search rows
    // come first so they win the dedupe below.
    const rows = [...(metricOptionsData?.data ?? []), ...(exactNameData?.data ?? [])];
    const apiOptions: MetricSelectorOption[] = rows.flatMap(option => {
      const metricName = option[TraceMetricKnownFieldKey.METRIC_NAME];

      const metricType = option[TraceMetricKnownFieldKey.METRIC_TYPE];
      const metricUnit = toQueryUnit(option[TraceMetricKnownFieldKey.METRIC_UNIT]);
      const value = makeMetricSelectValue({
        name: metricName,
        type: metricType,
        unit: metricUnit,
      });

      // Skip duplicate options. This can happen specifically for the edge case where
      // the API returns both null and "none" units for the same metric name and type
      // Since we treat them the same, we need to deduplicate them.
      if (seenValues.has(value)) {
        return [];
      }
      seenValues.add(value);

      const countField = option[`count(${TraceMetricKnownFieldKey.METRIC_NAME})`];
      const count =
        typeof countField === 'number'
          ? countField
          : typeof countField === 'string'
            ? Number(countField)
            : undefined;
      const lastSeen =
        option[`max(${TraceMetricKnownFieldKey.TIMESTAMP_PRECISE})`] === undefined
          ? undefined
          : Number(option[`max(${TraceMetricKnownFieldKey.TIMESTAMP_PRECISE})`]) /
            1_000_000;

      return [
        {
          kind: 'metric',
          label: metricName,
          value,
          metricType,
          metricName,
          metricUnit,
          count,
          lastSeen,
          trailingItems: () => (
            <MetricOptionTrailingItems metricType={metricType} metricUnit={metricUnit} />
          ),
        },
      ];
    });

    // A virtual metric is listed whenever its stored metric is, so it follows
    // the search and the data. The merged list stays sorted by name.
    const virtualOptions: MetricSelectorOption[] = (virtualMetrics ?? []).flatMap(
      virtual => {
        const source = apiOptions.find(
          option =>
            option.metricName === virtual.source.name &&
            option.metricType === virtual.source.type
        );
        if (!source) {
          return [];
        }
        return [
          {
            kind: 'metric',
            label: virtual.name,
            value: makeMetricSelectValue(virtual),
            metricType: virtual.type,
            metricName: virtual.name,
            metricUnit: virtual.unit,
            sourceMetric: virtual.source,
            count: source.count,
            lastSeen: source.lastSeen,
            trailingItems: () => (
              <MetricOptionTrailingItems
                metricType={virtual.type}
                metricUnit={virtual.unit}
              />
            ),
          },
        ];
      }
    );
    const virtualValues = new Set(virtualOptions.map(option => option.value));
    const allOptions = [
      ...apiOptions.filter(option => !virtualValues.has(option.value)),
      ...virtualOptions,
    ].toSorted((a, b) => a.metricName.localeCompare(b.metricName));

    let hasMatchedSelectedMetric = false;
    const hasExactSelectedMetric = allOptions.some(
      option => option.value === traceMetricSelectValue
    );
    const selectedApiOptions =
      traceMetric.unit === undefined && !hasExactSelectedMetric
        ? allOptions.map(option => {
            if (
              hasMatchedSelectedMetric ||
              option.metricName !== traceMetric.name ||
              option.metricType !== traceMetric.type
            ) {
              return option;
            }

            hasMatchedSelectedMetric = true;
            return {...option, value: traceMetricSelectValue};
          })
        : allOptions;

    // Prefer the API version of the selected metric (it has count/lastSeen),
    // falling back to the bare optionFromTraceMetric when the API hasn't
    // returned it (e.g. filtered by search or still loading).
    const selectedApiOption = selectedApiOptions.find(
      o => o.value === traceMetricSelectValue
    );
    const fallbackOption =
      optionFromTraceMetric && hasNoRecentData
        ? {
            ...optionFromTraceMetric,
            trailingItems: () => (
              <Fragment>
                <MetricOptionTrailingItems
                  metricType={optionFromTraceMetric.metricType}
                  metricUnit={traceMetricDisplayUnit}
                />
                <NoRecentDataTag />
              </Fragment>
            ),
          }
        : optionFromTraceMetric;
    const selectedOption = traceMetric.name
      ? (selectedApiOption ?? fallbackOption)
      : null;

    const options = [
      ...(selectedOption ? [selectedOption] : []),
      ...selectedApiOptions.filter(o => o.value !== selectedOption?.value),
    ];

    if (!fieldOption) {
      return options;
    }

    return [
      {
        kind: 'field',
        label: <em>{t('field')}</em>,
        textValue: t('field'),
        value: FIELD_OPTION_VALUE,
        tooltip: fieldOption.disabledReason,
        trailingItems: () => null,
      },
      ...options,
    ];
  }, [
    hasNoRecentData,
    traceMetricDisplayUnit,
    fieldOption,
    exactNameData,
    metricOptionsData,
    optionFromTraceMetric,
    traceMetric.name,
    traceMetric.type,
    traceMetric.unit,
    traceMetricSelectValue,
    virtualMetrics,
  ]);

  // Auto-select the first selectable metric when no metric is currently
  // selected. This handles the initial load case where the URL has no metric
  // param. Skip options the caller disables (e.g. counters for heat maps) so we
  // don't default into an invalid selection. If every option is disabled, leave
  // the slot empty rather than selecting a metric the caller marked invalid.
  //
  // TODO: This runs after paint, so when options are already cached the widget
  // builder preview renders one frame with no metric selected — briefly flashing
  // the "missing a metric" error before this fills it in. Worth resolving the
  // default synchronously (or otherwise closing that gap) so the preview never
  // flashes. See newWidgetBuilder's `isResolving`.
  useEffect(() => {
    // A default is for an empty slot, not for what's being typed. While typing,
    // the list can include a metric found by the typed name, which would get
    // picked mid-word.
    if (traceMetric.name || fieldOption?.isSelected || debouncedSearch) {
      return;
    }
    const firstSelectable = metricOptions.find(
      (option): option is MetricSelectorOption =>
        isMetricSelectorOption(option) &&
        option.value !== FIELD_OPTION_VALUE &&
        !getDisabledOptionReason?.(option) &&
        !skipDefaultOption?.(option)
    );
    if (firstSelectable) {
      onChange({
        name: firstSelectable.metricName,
        type: firstSelectable.metricType,
        unit: firstSelectable.metricUnit,
      });
    }
  }, [
    debouncedSearch,
    fieldOption?.isSelected,
    getDisabledOptionReason,
    metricOptions,
    onChange,
    skipDefaultOption,
    traceMetric.name,
  ]);

  // Show the previous options while a new search is loading so the list
  // doesn't flash empty during debounced re-fetches.
  const previousOptions = usePrevious(metricOptions);

  // Only show freeform once the search has settled
  const areOptionsCurrent =
    !isFetching && !isFetchingExactName && searchInputValue === debouncedSearch;
  const freeformName =
    allowFreeformMetric && areOptionsCurrent && !typedNameExists
      ? getFreeformName(
          searchInputValue,
          metricOptions.filter(isMetricSelectorOption).map(option => option.metricName)
        )
      : null;

  // Typing the exact name of the selected freeform metric offers to recreate it
  // with a new type and unit, reusing the same steps as adding one.
  const canEditSelectedFreeform =
    Boolean(allowFreeformMetric && hasNoRecentData && traceMetricType) &&
    !selectedVirtualMetric &&
    searchInputValue.trim() === traceMetric.name;

  const displayedOptions = useMemo((): MetricSelectorItem[] => {
    if (pendingFreeformName && pendingFreeformType) {
      const unitSearch = stepSearchValue.trim().toLowerCase();
      return FREEFORM_METRIC_UNITS.filter(({label, description}) =>
        `${label} ${description}`.toLowerCase().includes(unitSearch)
      ).map(({value: metricUnit, label, description}) => ({
        kind: 'freeformMetricUnit',
        metricUnit,
        label,
        textValue: label,
        value: `${FREEFORM_METRIC_UNIT_OPTION_PREFIX}${metricUnit}`,
        trailingItems: () => (
          <FreeformTypeDescription>{description}</FreeformTypeDescription>
        ),
      }));
    }
    if (pendingFreeformName) {
      const metricTypeSearch = stepSearchValue.trim().toLowerCase();
      return FREEFORM_METRIC_TYPES.filter(({label}) =>
        label.toLowerCase().includes(metricTypeSearch)
      ).map(({value: metricType, label, description}) => ({
        kind: 'freeformMetricType',
        metricType,
        label,
        textValue: label,
        value: `${FREEFORM_METRIC_TYPE_OPTION_PREFIX}${metricType}`,
        trailingItems: () => (
          <FreeformTypeDescription>{description}</FreeformTypeDescription>
        ),
      }));
    }
    const searchOptions = isFetching ? previousOptions : metricOptions;
    const options: MetricSelectorItem[] = canEditSelectedFreeform
      ? [
          {
            kind: 'freeform',
            metricName: traceMetric.name,
            label: (
              <FreeformOptionLabel icon={<IconRefresh size="xs" />}>
                {tct('Recreate freeform metric [name]', {
                  name: <FreeformName name={traceMetric.name} />,
                })}
              </FreeformOptionLabel>
            ),
            textValue: t('Recreate freeform metric %s', traceMetric.name),
            value: FREEFORM_RECREATE_OPTION_VALUE,
          },
          ...searchOptions,
        ]
      : searchOptions;
    if (!freeformName) {
      return options;
    }
    if (!isValidFreeformMetricName(freeformName)) {
      return [
        {
          kind: 'freeform',
          metricName: freeformName,
          isInvalid: true,
          label: INVALID_FREEFORM_METRIC_NAME_MESSAGE,
          textValue: INVALID_FREEFORM_METRIC_NAME_MESSAGE,
          value: FREEFORM_OPTION_VALUE,
        },
        ...options,
      ];
    }
    return [
      {
        kind: 'freeform',
        metricName: freeformName,
        label: (
          <FreeformOptionLabel>
            {tct('Use freeform metric [name]', {
              name: <FreeformName name={freeformName} />,
            })}
          </FreeformOptionLabel>
        ),
        textValue: freeformName,
        value: FREEFORM_OPTION_VALUE,
      },
      ...options,
    ];
  }, [
    canEditSelectedFreeform,
    freeformName,
    isFetching,
    stepSearchValue,
    traceMetric.name,
    pendingFreeformName,
    pendingFreeformType,
    previousOptions,
    metricOptions,
  ]);

  // Find the option with the longest label to render as a hidden element.
  // This reserves enough width for the overlay so it doesn't resize as
  // the user scrolls through the virtualized list.
  const longestOption = useMemo(() => {
    return displayedOptions.reduce<MetricSelectorItem | null>((longest, option) => {
      if (typeof option.label !== 'string' || option.label.length === 0) {
        return longest;
      }

      if (typeof longest?.label !== 'string') {
        return option;
      }

      return option.label.length > longest?.label.length ? option : longest;
    }, null);
  }, [displayedOptions]);

  // Some freeform metric types are invalid, e.g., heatmaps don't support counters
  const getOptionDisabledReason = useCallback(
    (option: MetricSelectorItem): string | undefined => {
      if (!getDisabledOptionReason) {
        return undefined;
      }
      if (isMetricSelectorOption(option)) {
        return getDisabledOptionReason(option);
      }
      if (option.kind === 'freeformMetricType' && pendingFreeformName) {
        return getDisabledOptionReason({
          kind: 'metric',
          label: pendingFreeformName,
          value: option.value,
          metricName: pendingFreeformName,
          metricType: option.metricType,
        });
      }
      return undefined;
    },
    [getDisabledOptionReason, pendingFreeformName]
  );

  // Attach a tooltip to options the caller disables, and collect their keys so
  // the combobox renders them disabled. Both no-op without getDisabledOptionReason.
  const displayedOptionsWithDisabledState = useMemo(() => {
    return displayedOptions.map(option => {
      if (option.kind === 'field') {
        return option;
      }
      const reason = getOptionDisabledReason(option);
      return reason ? {...option, tooltip: reason} : option;
    });
  }, [displayedOptions, getOptionDisabledReason]);

  const disabledOptionKeys = useMemo(() => {
    return new Set(
      displayedOptions
        .filter(option => {
          if (option.kind === 'field') {
            return Boolean(fieldOption?.disabledReason);
          }
          if (option.kind === 'freeform' && option.isInvalid) {
            return true;
          }
          return Boolean(getOptionDisabledReason(option));
        })
        .map(option => option.value)
    );
  }, [displayedOptions, fieldOption?.disabledReason, getOptionDisabledReason]);

  const displayedOptionsMap = useMemo(
    () =>
      new Map(displayedOptionsWithDisabledState.map(option => [option.value, option])),
    [displayedOptionsWithDisabledState]
  );

  function handleOverlayOpenChange(open: boolean) {
    if (open) {
      nextFrameCallback(() => {
        if (scrollElementRef.current) {
          scrollElementRef.current.scrollTop = 0;
        }
        searchRef.current?.focus({preventScroll: true});
      });
      return;
    }

    setSearchInputValue('');
    setStepSearchValue('');
    setPendingFreeformName(null);
    setPendingFreeformType(null);
    comboBoxState.selectionManager.setFocused(false);
    comboBoxState.selectionManager.setFocusedKey(null);
    nextFrameCallback(() => {
      // Focus in the same frame as this check. Deferring it again would take focus
      // from a field the user moved to in between.
      if (
        document.activeElement === document.body ||
        triggerRef.current?.contains(document.activeElement) ||
        popoverRef.current?.contains(document.activeElement)
      ) {
        triggerRef.current?.focus();
      }
    });
  }

  const comboBoxState = useComboBoxState<MetricSelectorItem>({
    children: (item: MetricSelectorItem) => (
      <Item key={item.value} textValue={item.textValue}>
        {item.label}
      </Item>
    ),
    items: displayedOptionsWithDisabledState,
    disabledKeys: disabledOptionKeys,
    allowsEmptyCollection: true,
    shouldCloseOnBlur: false,
    menuTrigger: 'manual',
    defaultFilter: () => true,
    inputValue: pendingFreeformName ? stepSearchValue : searchInputValue,
    onInputChange: pendingFreeformName ? setStepSearchValue : setSearchInputValue,
    value: fieldOption?.isSelected
      ? FIELD_OPTION_VALUE
      : traceMetric.name
        ? traceMetricSelectValue
        : null,
    // This intentionally uses the legacy callback because selecting the current metric
    // still needs to normalize stale aggregate metadata. `onChange` only fires when the
    // value changes.
    onSelectionChange: key => {
      if (!key) {
        return;
      }
      if (String(key) === FIELD_OPTION_VALUE && fieldOption) {
        fieldOption.onSelect();
        comboBoxState.toggle();
        return;
      }
      const selectedOption = displayedOptionsMap.get(String(key));
      switch (selectedOption?.kind) {
        case 'freeform':
          if (selectedOption.isInvalid) {
            return;
          }
          setPendingFreeformName(selectedOption.metricName);
          setStepSearchValue('');
          return;
        case 'freeformMetricType':
          if (pendingFreeformName) {
            setPendingFreeformType(selectedOption.metricType);
            setStepSearchValue('');
          }
          return;
        case 'freeformMetricUnit':
          if (pendingFreeformName && pendingFreeformType) {
            onChange({
              name: pendingFreeformName,
              type: pendingFreeformType,
              unit: selectedOption.metricUnit,
            });
            comboBoxState.toggle();
          }
          return;
        case 'metric':
          onChange({
            name: selectedOption.metricName,
            type: selectedOption.metricType,
            unit: selectedOption.metricUnit,
          });
          // close() commits the previous controlled value, which calls
          // onSelectionChange again with the stale key and reverts the selection.
          comboBoxState.toggle();
          return;
        default:
          return;
      }
    },
    onOpenChange: handleOverlayOpenChange,
  });

  const {
    isOpen,
    state: overlayState,
    triggerProps,
    overlayProps,
    arrowProps: overlayArrowProps,
    triggerRef,
  } = useOverlay({
    type: 'listbox',
    position: lockedPlacement ?? 'bottom-start',
    flipOptions: lockedPlacement ? NO_FLIP : undefined,
    offset: 6,
    isOpen: comboBoxState.isOpen,
    isKeyboardDismissDisabled: true,
    disableTrigger: isFetching && !traceMetric.name,
    onOpenChange: open => {
      if (open === comboBoxState.isOpen) {
        return;
      }

      if (open) {
        comboBoxState.open();
      } else {
        // close() commits the controlled value before dismissing, which calls
        // onSelectionChange again even though no item was selected.
        comboBoxState.toggle();
      }
    },
  });

  // Follow the overlay's side while the metric list shows, so it's frozen at that
  // side once the freeform steps start.
  if (!pendingFreeformName && freeformPlacement !== overlayArrowProps.placement) {
    setFreeformPlacement(overlayArrowProps.placement);
  }

  const {inputProps: comboBoxInputProps, listBoxProps} = useComboBox<MetricSelectorItem>(
    {
      'aria-labelledby': triggerId,
      listBoxRef: listElementRef,
      inputRef: searchRef,
      popoverRef,
      shouldFocusWrap: true,
    },
    comboBoxState
  );

  // Go back a step when adding a freeform metric.
  // Backspace works when the input is empty, escape always works
  function handleSearchInputKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    // With nothing highlighted, Enter would close the picker and lose the
    // freeform metric, so pick the only match or stay on the step.
    if (
      pendingFreeformName &&
      e.key === 'Enter' &&
      comboBoxState.selectionManager.focusedKey === null
    ) {
      e.preventDefault();
      const enabledOptions = displayedOptions.filter(
        option => !disabledOptionKeys.has(option.value)
      );
      if (enabledOptions.length === 1) {
        comboBoxState.setSelectedKey(enabledOptions[0]!.value);
      }
      return;
    }
    const isStepBack =
      e.key === 'Escape' ||
      (e.key === 'Backspace' && !e.repeat && stepSearchValue === '');
    if (!isStepBack || !pendingFreeformName) {
      comboBoxInputProps.onKeyDown?.(e);
      return;
    }
    e.preventDefault();
    setStepSearchValue('');
    if (pendingFreeformType) {
      setPendingFreeformType(null);
    } else {
      setPendingFreeformName(null);
    }
  }

  const collectionItems = useMemo(
    () => [...comboBoxState.collection],
    [comboBoxState.collection]
  );
  const focusedKey = comboBoxState.selectionManager.focusedKey;

  const {totalSize, virtualItems, virtualizer} = useVirtualRows({
    count: collectionItems.length,
    getScrollElement: () => scrollElementRef.current,
    estimateSize: () => METRIC_SELECTOR_OPTION_HEIGHT,
    overscan: 20,
  });

  const focusedOption = focusedKey ? displayedOptionsMap.get(String(focusedKey)) : null;
  const highlightedOption =
    focusedOption && isMetricSelectorOption(focusedOption) ? focusedOption : null;

  const {keyboardProps: triggerKeyboardProps} = useKeyboard({
    onKeyDown: e => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        overlayState.open();
      } else {
        e.continuePropagation();
      }
    },
  });

  const mergedTriggerProps = mergeProps(triggerProps, triggerKeyboardProps, {
    id: triggerId,
  });

  const isOverlayAboveTrigger = overlayArrowProps.placement?.startsWith('top') ?? false;
  const activeOptionIndex = focusedKey
    ? collectionItems.findIndex(item => item.key === focusedKey)
    : -1;

  const updateSidePanelAnchorOffset = useCallback(() => {
    const optionElement = listElementRef.current?.querySelector<HTMLElement>(
      `[data-index="${activeOptionIndex}"]`
    );
    const popoverElement = popoverRef.current;

    if (!isOpen || !optionElement || !popoverElement) {
      setSidePanelAnchorOffset(null);
      return;
    }

    const optionRect = optionElement.getBoundingClientRect();
    const popoverRect = popoverElement.getBoundingClientRect();
    const sidePanelRect = sidePanelRef.current?.getBoundingClientRect();
    const optionCenter = optionRect.top + optionRect.height / 2;
    const sidePanelHeight = sidePanelRect?.height ?? 0;
    const offset = isOverlayAboveTrigger
      ? popoverRect.bottom - optionCenter - sidePanelHeight / 2
      : optionCenter - popoverRect.top - sidePanelHeight / 2;
    const maxOffset = Math.max(0, popoverRect.height - sidePanelHeight);

    setSidePanelAnchorOffset(Math.min(Math.max(0, offset), maxOffset));
  }, [activeOptionIndex, isOpen, isOverlayAboveTrigger]);

  // Measure after commits that change the focused option, the open state, or the
  // placement. That also covers the panel mounting, since it only needs an offset
  // while an option is focused. The offset isn't an input here, so applying it
  // can't trigger another measurement.
  useLayoutEffect(() => {
    updateSidePanelAnchorOffset();
  }, [updateSidePanelAnchorOffset]);

  // Fall back to rendering all items when the virtualizer can't measure
  // the scroll container (e.g. in tests where the DOM has no layout).
  const itemsToRender =
    virtualItems.length > 0 || collectionItems.length === 0
      ? virtualItems
      : collectionItems.map((_, index) => ({
          index,
          key: index,
          start: 0,
          end: 0,
          size: METRIC_SELECTOR_OPTION_HEIGHT,
          lane: 0,
        }));

  const sidePanelAnchorPosition =
    sidePanelAnchorOffset === null ? '0px' : (`${sidePanelAnchorOffset}px` as const);
  const hasSelectedMetric =
    Boolean(highlightedOption) ||
    (!focusedOption && Boolean(traceMetric.name) && !fieldOption?.isSelected);

  return (
    <Container width="100%" position="relative">
      <OverlayTrigger.Button
        {...mergedTriggerProps}
        style={{width: '100%', fontWeight: 'bold', textAlign: 'left'}}
        disabled={isFetching && !traceMetric.name}
        tooltipProps={{
          title: fieldOption?.isSelected ? t('field') : traceMetric.name || t('None'),
        }}
      >
        {fieldOption?.isSelected ? (
          <Text ellipsis italic>
            {t('field')}
          </Text>
        ) : hasNoRecentData ? (
          <Flex gap="sm" align="center" minWidth="0">
            <Text ellipsis>{traceMetric.name}</Text>
            <NoRecentDataTag />
          </Flex>
        ) : (
          <Text ellipsis>{traceMetric.name || t('None')}</Text>
        )}
      </OverlayTrigger.Button>
      {maybePortal(
        <PositionWrapper
          zIndex={
            usePortal ? theme.zIndex.widgetBuilderDrawer + 1 : theme.zIndex.dropdown
          }
          {...overlayProps}
          style={{...overlayProps.style, display: isOpen ? 'block' : 'none'}}
        >
          {isOpen ? (
            <MetricSelectorOverlay
              ref={popoverRef}
              style={{display: 'flex', flexDirection: 'column'}}
            >
              <FocusScope contain>
                <Flex
                  minHeight="0"
                  direction={{
                    'screen:xs': isOverlayAboveTrigger ? 'column-reverse' : 'column',
                    'screen:md': 'row',
                  }}
                >
                  <Stack
                    minWidth="400px"
                    minHeight={`${METRIC_SELECTOR_DROPDOWN_MIN_HEIGHT}px`}
                    maxHeight={`${METRIC_SELECTOR_DROPDOWN_MAX_HEIGHT}px`}
                    borderBottomColor={
                      isOverlayAboveTrigger
                        ? undefined
                        : {'screen:xs': 'primary', 'screen:md': undefined}
                    }
                    borderTopColor={
                      isOverlayAboveTrigger
                        ? {'screen:xs': 'primary', 'screen:md': undefined}
                        : undefined
                    }
                    width="100%"
                  >
                    <Flex align="center" justify="between" padding="sm lg">
                      <Text size="sm" bold ellipsis>
                        {pendingFreeformName && pendingFreeformType
                          ? tct('Choose a unit for [name]', {
                              name: <Text monospace>{pendingFreeformName}</Text>,
                            })
                          : pendingFreeformName
                            ? tct('Choose a metric type for [name]', {
                                name: <Text monospace>{pendingFreeformName}</Text>,
                              })
                            : t('Application Metrics')}
                      </Text>
                      {isFetching ? (
                        <LoadingIndicator size={12} style={{margin: 0}} />
                      ) : null}
                    </Flex>
                    <Container padding="0 xs">
                      <InputGroup>
                        <InputGroup.LeadingItems disablePointerEvents>
                          <Flex
                            paddingLeft="2xs"
                            align="center"
                            justify="center"
                            style={{transform: 'translateY(1px) translateX(1px)'}}
                          >
                            <IconSearch size="xs" variant="muted" />
                          </Flex>
                        </InputGroup.LeadingItems>
                        <InputGroup.Input
                          {...comboBoxInputProps}
                          onKeyDown={handleSearchInputKeyDown}
                          placeholder={
                            pendingFreeformName && pendingFreeformType
                              ? t('Search units\u2026')
                              : pendingFreeformName
                                ? t('Search metric types\u2026')
                                : t('Search application metrics\u2026')
                          }
                          size="xs"
                          ref={searchRef}
                        />
                      </InputGroup>
                    </Container>
                    <Container
                      ref={scrollElementRef}
                      overflowY="auto"
                      flex="1"
                      minHeight="0"
                      padding="xs 0"
                      onScroll={updateSidePanelAnchorOffset}
                    >
                      {/* Hidden element that reserves width based on the longest option label */}
                      {longestOption ? (
                        <Container
                          aria-hidden
                          visibility="hidden"
                          height={0}
                          overflow="hidden"
                        >
                          <ListItem
                            as="div"
                            size="md"
                            label={longestOption.label}
                            leadingItems={
                              <Fragment>
                                <LeadWrap>
                                  <IconCheckmark size="sm" />
                                </LeadWrap>
                              </Fragment>
                            }
                            trailingItems={longestOption.trailingItems}
                          />
                        </Container>
                      ) : null}
                      {collectionItems.length === 0 ? (
                        <Flex align="center" justify="center" padding="xl">
                          <Text variant="muted" size="sm">
                            {pendingFreeformName && pendingFreeformType
                              ? t('No units found')
                              : pendingFreeformName
                                ? t('No metric types found')
                                : t('No application metrics found')}
                          </Text>
                        </Flex>
                      ) : (
                        <Container
                          width="100%"
                          position="relative"
                          style={{height: `${totalSize}px`}}
                        >
                          <Container
                            width="100%"
                            position="absolute"
                            top={0}
                            left={0}
                            style={{
                              transform: `translateY(${itemsToRender[0]?.start ?? 0}px)`,
                            }}
                          >
                            <ListWrap
                              id={listBoxProps.id}
                              aria-label={listBoxProps['aria-label']}
                              aria-labelledby={listBoxProps['aria-labelledby']}
                              role="listbox"
                              style={{padding: 0}}
                              ref={listElementRef}
                            >
                              {itemsToRender.map(virtualRow => {
                                const item = collectionItems[virtualRow.index];
                                if (item?.type !== 'item') {
                                  return null;
                                }

                                return (
                                  <MetricListBoxOption
                                    key={item.key}
                                    item={item}
                                    listState={comboBoxState}
                                    size="md"
                                    dataIndex={virtualRow.index}
                                    measureRef={virtualizer.measureElement}
                                  />
                                );
                              })}
                            </ListWrap>
                          </Container>
                        </Container>
                      )}
                    </Container>
                  </Stack>
                  {hasSelectedMetric ? (
                    <SidePanel
                      ref={sidePanelRef}
                      top={
                        isOverlayAboveTrigger
                          ? undefined
                          : {'screen:xs': 'auto', 'screen:md': sidePanelAnchorPosition}
                      }
                      bottom={
                        isOverlayAboveTrigger
                          ? {'screen:xs': 'auto', 'screen:md': sidePanelAnchorPosition}
                          : undefined
                      }
                      width={{'screen:xs': '100%', 'screen:md': '280px'}}
                      padding="lg"
                      minHeight="0"
                    >
                      <MetricDetailPanel
                        metric={highlightedOption ?? optionFromTraceMetric}
                      />
                    </SidePanel>
                  ) : null}
                </Flex>
              </FocusScope>
            </MetricSelectorOverlay>
          ) : null}
        </PositionWrapper>,
        usePortal
      )}
    </Container>
  );
}

const MetricSelectorOverlay = styled(Overlay)`
  @media (min-width: ${p => p.theme.breakpoints.md}) {
    overflow: visible;
  }
`;

const SidePanel = styled(Container)`
  @media (min-width: ${p => p.theme.breakpoints.md}) {
    position: absolute;
    left: 100%;
    max-height: calc(100vh - 32px);
    overflow-y: auto;
    background: ${p => p.theme.tokens.background.primary};
    border: 1px solid ${p => p.theme.tokens.border.primary};
    border-radius: ${p => p.theme.radius.md};
  }
`;
