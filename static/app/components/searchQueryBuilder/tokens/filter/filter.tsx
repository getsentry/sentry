import {useLayoutEffect, useMemo, useRef, useState} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {useFocusWithin} from '@react-aria/interactions';
import {mergeProps} from '@react-aria/utils';
import type {ListState} from '@react-stately/list';
import type {Node} from '@react-types/shared';
import {IconClose} from '@sentry/icons/close';

import {Chip} from '@sentry/scraps/chip';
import {Container} from '@sentry/scraps/layout';

import {
  useSearchQueryBuilderConfig,
  useSearchQueryBuilderLayout,
  useSearchQueryBuilderState,
} from 'sentry/components/searchQueryBuilder/context';
import {useQueryBuilderGridItem} from 'sentry/components/searchQueryBuilder/hooks/useQueryBuilderGridItem';
import {renderGridCell} from 'sentry/components/searchQueryBuilder/tokens/components';
import {InvalidTokenTooltip} from 'sentry/components/searchQueryBuilder/tokens/invalidTokenTooltip';
import {isInvalidFilterKey} from 'sentry/components/searchQueryBuilder/utils';
import {
  FilterType,
  InvalidReason,
  Token,
  type ParseResultToken,
  type TokenResult,
} from 'sentry/components/searchSyntax/parser';
import {getKeyLabel, getKeyName} from 'sentry/components/searchSyntax/utils';
import {isQueryBuilderPanelChrome} from 'sentry/components/tokenizedInput/token/comboBoxLayout';
import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import {middleEllipsis} from 'sentry/utils/string/middleEllipsis';

import {AggregateKey} from './aggregateKey';
import {AggregateKeyVisual} from './aggregateKeyVisual';
import {FilterKey} from './filterKey';
import {FilterOperator} from './filterOperator';
import {FilterValueText} from './filterValueText';
import {getOperatorInfo} from './getOperatorInfo';
import {UnstyledButton} from './unstyledButton';
import {useEditingMinWidth} from './useEditingMinWidth';
import {useFilterButtonProps} from './useFilterButtonProps';
import {isAggregateFilterToken} from './utils';
import {SearchQueryBuilderValueCombobox} from './valueCombobox';

interface SearchQueryTokenProps {
  item: Node<ParseResultToken>;
  state: ListState<ParseResultToken>;
  token: TokenResult<Token.FILTER>;
}

interface FilterValueProps extends SearchQueryTokenProps {
  filterRef: React.RefObject<HTMLDivElement | null>;
  onActiveChange: (active: boolean) => void;
}

function FilterValue({token, state, item, filterRef, onActiveChange}: FilterValueProps) {
  const ref = useRef<HTMLDivElement>(null);
  const {dispatch, focusOverride} = useSearchQueryBuilderState();
  const {menuPresentation, panelRef, portalTarget} = useSearchQueryBuilderLayout();

  const [editSource, setEditSource] = useState<'click' | 'focusOverride' | false>(false);

  useLayoutEffect(() => {
    if (
      !editSource &&
      focusOverride?.itemKey === item.key &&
      focusOverride.part === 'value'
    ) {
      // oxlint-disable-next-line react/set-state-in-effect
      setEditSource('focusOverride');
      onActiveChange(true);
      dispatch({type: 'RESET_FOCUS_OVERRIDE'});
    }
  }, [dispatch, editSource, focusOverride, item.key, onActiveChange]);

  const {focusWithinProps} = useFocusWithin({
    onBlurWithin: event => {
      if (
        menuPresentation === 'panel' &&
        event.relatedTarget instanceof Node &&
        isQueryBuilderPanelChrome(event.relatedTarget, panelRef.current, portalTarget)
      ) {
        return;
      }
      setEditSource(false);
    },
  });

  const filterButtonProps = useFilterButtonProps({state, item});
  const {showAllFilterValues} = useSearchQueryBuilderLayout();
  const editingWidth = useEditingMinWidth<HTMLButtonElement>();

  if (editSource) {
    return (
      <ValueEditing
        ref={ref}
        style={{minWidth: editingWidth.minWidth}}
        {...mergeProps(focusWithinProps, filterButtonProps)}
      >
        <SearchQueryBuilderValueCombobox
          token={token}
          wrapperRef={ref}
          editingCommittedValue={editSource === 'click'}
          onDelete={() => {
            filterRef.current?.focus();
            state.selectionManager.setFocusedKey(item.key);
            setEditSource(false);
            onActiveChange(false);
          }}
          onCommit={() => {
            setEditSource(false);
            onActiveChange(false);
            dispatch({type: 'COMMIT_QUERY'});
            // Committing on blur must not move focus back into a dismissed panel.
            if (
              state.collection.getKeyAfter(item.key) &&
              (menuPresentation !== 'panel' ||
                panelRef.current?.contains(document.activeElement))
            ) {
              state.selectionManager.setFocusedKey(
                state.collection.getKeyAfter(item.key)
              );
            }
          }}
        />
      </ValueEditing>
    );
  }

  return (
    <ValueButton
      ref={editingWidth.ref}
      aria-label={t('Edit value for filter: %s', getKeyName(token.key))}
      onClick={() => {
        editingWidth.capture();
        setEditSource('click');
        onActiveChange(true);
      }}
      showAllValues={showAllFilterValues}
      {...filterButtonProps}
    >
      <FilterValueText token={token} />
    </ValueButton>
  );
}

function FilterDelete({token, state, item}: SearchQueryTokenProps) {
  const {dispatch} = useSearchQueryBuilderState();
  const filterButtonProps = useFilterButtonProps({state, item});

  return (
    <DeleteButton
      aria-label={t('Remove filter: %s', getKeyName(token.key))}
      onClick={() => {
        dispatch({type: 'DELETE_TOKEN', token});
      }}
      {...filterButtonProps}
    >
      <IconClose size="xs" />
    </DeleteButton>
  );
}

export function SearchQueryBuilderFilter({item, state, token}: SearchQueryTokenProps) {
  const theme = useTheme();
  const ref = useRef<HTMLDivElement>(null);
  const [filterMenuOpen, setFilterMenuOpen] = useState(false);

  const isFocused = item.key === state.selectionManager.focusedKey;

  const {dispatch} = useSearchQueryBuilderState();
  const {
    allowRegexOperators,
    disabled,
    disallowNegation,
    filterKeyAliases,
    getFieldDefinition,
    invalidFilterKeyMessage,
    invalidFilterKeys,
  } = useSearchQueryBuilderConfig();
  const {showAllFilterValues} = useSearchQueryBuilderLayout();
  const {rowProps, gridCellProps} = useQueryBuilderGridItem(item, state, ref);

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Backspace' || e.key === 'Delete') {
      e.preventDefault();
      e.stopPropagation();

      // Only delete if full filter token is focused, otherwise focus it
      if (ref.current === document.activeElement) {
        dispatch({type: 'DELETE_TOKEN', token});
      } else {
        ref.current?.focus();
      }
    }
  };

  // oxlint-disable-next-line react/refs
  const modifiedRowProps = mergeProps(rowProps, {
    tabIndex: isFocused ? 0 : -1,
    onKeyDown,
  });

  const hasTokenInvalid =
    'invalid' in token &&
    defined(token.invalid) &&
    !(filterMenuOpen && token.invalid.type === InvalidReason.FILTER_MUST_HAVE_VALUE);
  const tokenHasWarning = 'warning' in token && defined(token.warning);
  const filterKeyName = getKeyName(token.key, {aggregateWithArgs: true});
  const keyIsInvalid = isInvalidFilterKey(token.key, invalidFilterKeys, filterKeyAliases);
  const tokenHasError = hasTokenInvalid || keyIsInvalid;

  // A disabled builder renders a readonly chip, which shows the sections'
  // children as plain text instead of their `render` controls.
  const operatorLabel = useMemo(
    () =>
      getOperatorInfo({
        filterToken: token,
        fieldDefinition: getFieldDefinition(token.key.text),
        disallowNegation,
        allowRegexOperators,
      }).label,
    [token, getFieldDefinition, disallowNegation, allowRegexOperators]
  );

  return (
    // Leaves room for the text cursor next to a token that fills the whole row
    <Container maxWidth={`calc(100% - ${theme.space['2xl']})`}>
      {props => (
        <InvalidTokenTooltip
          token={token}
          state={state}
          item={item}
          forceVisible={filterMenuOpen ? false : undefined}
          warning={
            keyIsInvalid && !hasTokenInvalid
              ? (invalidFilterKeyMessage ??
                t('Invalid key. "%s" is not a supported search key.', filterKeyName))
              : undefined
          }
        >
          <Chip.Root
            ref={ref}
            size="sm"
            focus="manual"
            readonly={disabled}
            multiline={showAllFilterValues}
            state={tokenHasError ? 'invalid' : tokenHasWarning ? 'warning' : undefined}
            aria-label={token.text}
            aria-invalid={tokenHasError}
            {...props}
            {...modifiedRowProps}
          >
            {token.filter === FilterType.IS || token.filter === FilterType.HAS ? null : (
              <Chip.Property
                render={renderGridCell(
                  gridCellProps,
                  isAggregateFilterToken(token) ? (
                    <AggregateKey
                      filterRef={ref}
                      item={item}
                      token={token}
                      state={state}
                      onActiveChange={setFilterMenuOpen}
                    />
                  ) : (
                    <FilterKey
                      token={token}
                      state={state}
                      item={item}
                      onActiveChange={setFilterMenuOpen}
                    />
                  )
                )}
              >
                {isAggregateFilterToken(token) ? (
                  <AggregateKeyVisual token={token} />
                ) : (
                  middleEllipsis(getKeyLabel(token.key), 40, /[\s-_:]/)
                )}
              </Chip.Property>
            )}
            <Chip.Operator
              render={renderGridCell(
                gridCellProps,
                <FilterOperator
                  token={token}
                  state={state}
                  item={item}
                  onOpenChange={setFilterMenuOpen}
                />
              )}
            >
              {operatorLabel}
            </Chip.Operator>
            <Chip.Value
              ellipsis
              render={renderGridCell(
                gridCellProps,
                <FilterValue
                  token={token}
                  state={state}
                  item={item}
                  filterRef={ref}
                  onActiveChange={setFilterMenuOpen}
                />
              )}
            >
              <Container maxWidth={showAllFilterValues ? undefined : '400px'}>
                <FilterValueText token={token} />
              </Container>
            </Chip.Value>
            <Chip.Dismiss
              render={renderGridCell(
                gridCellProps,
                <FilterDelete token={token} state={state} item={item} />
              )}
            />
          </Chip.Root>
        </InvalidTokenTooltip>
      )}
    </Container>
  );
}

const ValueButton = styled(UnstyledButton)<{showAllValues: boolean}>`
  color: inherit;
  width: 100%;
  max-width: ${p => (p.showAllValues ? 'none' : '400px')};
`;

const ValueEditing = styled('div')`
  max-width: 100%;
`;

const DeleteButton = styled(UnstyledButton)`
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  color: inherit;
`;
