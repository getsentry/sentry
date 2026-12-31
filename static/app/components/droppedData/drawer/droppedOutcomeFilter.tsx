import {Fragment, useCallback, useLayoutEffect, useRef, useState} from 'react';

import {Badge} from '@sentry/scraps/badge';
import {
  CompactSelect,
  MenuComponents,
  type SelectOption,
  type SelectSection,
} from '@sentry/scraps/compactSelect';
import {Container, Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {Count} from 'sentry/components/count';
import {outcomeLabel} from 'sentry/components/droppedData/outcomes';
import {
  dropKindOf,
  dropKindsOf,
  isUnexpectedKind,
  outcomeOfKind,
  pickedDropKinds,
  type DropKind,
  type DroppedOutcomeFilter as DroppedOutcomeFilterValue,
} from 'sentry/components/droppedData/outcomeSections';
import type {OutcomeRow} from 'sentry/components/droppedData/types';
import {useStagedCompactSelect} from 'sentry/components/pageFilters/useStagedCompactSelect';
import {t} from 'sentry/locale';

import type {OutcomeColors} from './outcomeColors';

const ALL_DROPS_VALUE = '__all_drops__';

type DroppedOutcomeOption = DropKind | typeof ALL_DROPS_VALUE;

function isSameKinds(a: readonly DropKind[], b: readonly DropKind[]): boolean {
  return new Set(a).symmetricDifference(new Set(b)).size === 0;
}

interface DroppedOutcomeFilterProps {
  colors: OutcomeColors;
  droppedEvents: OutcomeRow[];
  onChange: (filter: DroppedOutcomeFilterValue) => void;
  value: DroppedOutcomeFilterValue;
}

export function DroppedOutcomeFilter({
  colors,
  droppedEvents,
  value,
  onChange,
}: DroppedOutcomeFilterProps) {
  const kinds = dropKindsOf(droppedEvents);
  const unexpectedKinds = kinds.filter(isUnexpectedKind);
  const expectedKinds = kinds.filter(kind => !isUnexpectedKind(kind));
  const picked = pickedDropKinds(value, kinds);

  const [stagedIsEmpty, setStagedIsEmpty] = useState(picked.length === 0);

  const countOf = (kind?: DropKind) =>
    droppedEvents.reduce(
      (sum, event) =>
        kind === undefined || dropKindOf(event) === kind ? sum + event.count : sum,
      0
    );

  const changeKinds = (nextOptions: DroppedOutcomeOption[]) => {
    const nextKinds = nextOptions.includes(ALL_DROPS_VALUE)
      ? []
      : nextOptions.filter(option => option !== ALL_DROPS_VALUE);
    const nextFilter: DroppedOutcomeFilterValue =
      nextKinds.length === 0
        ? []
        : isSameKinds(nextKinds, unexpectedKinds)
          ? 'unexpected'
          : nextKinds.length === kinds.length
            ? []
            : nextKinds;
    const isUnchanged =
      value === 'unexpected' || nextFilter === 'unexpected'
        ? value === nextFilter
        : nextFilter.length === 0
          ? value.length === 0
          : isSameKinds(nextFilter, picked);
    if (!isUnchanged) {
      onChange(nextFilter);
    }
  };

  const toggleKindRef = useRef<((kind: DropKind) => void) | undefined>(undefined);
  const dispatchRef = useRef<
    | ReturnType<typeof useStagedCompactSelect<DroppedOutcomeOption>>['dispatch']
    | undefined
  >(undefined);
  const allOption: SelectOption<DroppedOutcomeOption> = {
    value: ALL_DROPS_VALUE,
    label: t('All'),
    textValue: t('All'),
    leadingItems: () => (
      <MenuComponents.Checkbox
        checked={stagedIsEmpty}
        onChange={() => dispatchRef.current?.({type: 'set staged', value: []})}
        aria-label={t('Select All')}
        tabIndex={-1}
      />
    ),
    trailingItems: (
      <Text variant="muted" size="sm">
        <Count value={countOf()} />
      </Text>
    ),
  };
  const toOption = (kind: DropKind): SelectOption<DroppedOutcomeOption> => {
    const outcome = outcomeOfKind(kind);
    const label = outcomeLabel(outcome);
    return {
      value: kind,
      label,
      leadingItems: (state: {isSelected: boolean}) => (
        <Fragment>
          <MenuComponents.Checkbox
            checked={state.isSelected}
            onChange={() => toggleKindRef.current?.(kind)}
            aria-label={t('Select %s', label)}
            tabIndex={-1}
          />
          <Container
            as="span"
            width="8px"
            height="8px"
            radius="full"
            style={{backgroundColor: colors[outcome]}}
          />
        </Fragment>
      ),
      trailingItems: (
        <Text variant="muted" size="sm">
          <Count value={countOf(kind)} />
        </Text>
      ),
    };
  };
  const sections: Array<SelectSection<DroppedOutcomeOption>> = [
    {key: 'unexpected', label: t('Unexpected'), options: unexpectedKinds.map(toOption)},
    {key: 'expected', label: t('Expected'), options: expectedKinds.map(toOption)},
  ];

  const handleStagedValueChange = useCallback((staged: DroppedOutcomeOption[]) => {
    if (staged.includes(ALL_DROPS_VALUE)) {
      dispatchRef.current?.({type: 'set staged', value: []});
    }
    setStagedIsEmpty(staged.length === 0);
  }, []);

  const kindSelect = useStagedCompactSelect<DroppedOutcomeOption>({
    value: picked,
    options: [allOption, ...sections.filter(section => section.options.length > 0)],
    onChange: changeKinds,
    onStagedValueChange: handleStagedValueChange,
    multiple: true,
  });
  // Event handlers should see the latest committed selection.
  useLayoutEffect(() => {
    toggleKindRef.current = kindSelect.toggleOption;
    dispatchRef.current = kindSelect.dispatch;
  }, [kindSelect, toggleKindRef, dispatchRef]);
  const hasStagedKinds =
    new Set(kindSelect.value).symmetricDifference(new Set(picked)).size > 0;

  const triggerLabel =
    picked.length === 0 ? (
      t('All')
    ) : isSameKinds(picked, unexpectedKinds) ? (
      t('Unexpected')
    ) : isSameKinds(picked, expectedKinds) ? (
      t('Expected')
    ) : (
      <Flex align="center" gap="xs" minWidth="0">
        <Text ellipsis>{outcomeLabel(outcomeOfKind(picked[0]!))}</Text>
        {picked.length > 1 && <Badge variant="muted">{`+${picked.length - 1}`}</Badge>}
      </Flex>
    );

  return (
    <CompactSelect
      mode="grid"
      multiple
      size="sm"
      {...kindSelect.compactSelectProps}
      search={false}
      menuWidth="max-content"
      menuHeaderTrailingItems={
        kindSelect.value.length > 0 ? (
          <MenuComponents.ResetButton
            onClick={() => {
              kindSelect.dispatch({type: 'remove staged'});
              changeKinds([]);
            }}
          />
        ) : null
      }
      menuFooter={
        hasStagedKinds ? (
          <Flex gap="md" align="center" justify="end">
            <MenuComponents.CancelButton
              onClick={() => kindSelect.dispatch({type: 'remove staged'})}
            />
            <MenuComponents.ApplyButton
              onClick={() => {
                kindSelect.dispatch({type: 'remove staged'});
                changeKinds(kindSelect.value);
              }}
            />
          </Flex>
        ) : null
      }
      trigger={triggerProps => (
        <OverlayTrigger.Button {...triggerProps} aria-label={t('Dropped outcomes')}>
          {triggerLabel}
        </OverlayTrigger.Button>
      )}
    />
  );
}
