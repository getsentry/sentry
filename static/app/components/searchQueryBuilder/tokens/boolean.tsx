import {useRef, useState} from 'react';
import styled from '@emotion/styled';
import {useFocusWithin} from '@react-aria/interactions';
import {mergeProps} from '@react-aria/utils';
import type {ListState} from '@react-stately/list';
import type {Node} from '@react-types/shared';
import {IconClose} from '@sentry/icons/close';

import {Chip} from '@sentry/scraps/chip';
import {CompactSelect} from '@sentry/scraps/compactSelect';

import {
  useSearchQueryBuilderConfig,
  useSearchQueryBuilderState,
} from 'sentry/components/searchQueryBuilder/context';
import {useQueryBuilderGridItem} from 'sentry/components/searchQueryBuilder/hooks/useQueryBuilderGridItem';
import type {
  ParseResultToken,
  Token,
  TokenResult,
} from 'sentry/components/searchSyntax/parser';
import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';

import {UnstyledButton} from './filter/unstyledButton';
import {useFilterButtonProps} from './filter/useFilterButtonProps';
import {renderGridCell} from './components';
import {InvalidTokenTooltip} from './invalidTokenTooltip';

type SearchQueryBuilderBooleanProps = {
  item: Node<ParseResultToken>;
  state: ListState<ParseResultToken>;
  token: TokenResult<Token.LOGIC_BOOLEAN>;
};

function FilterDelete({token, state, item}: SearchQueryBuilderBooleanProps) {
  const {dispatch} = useSearchQueryBuilderState();
  const {disabled} = useSearchQueryBuilderConfig();
  const filterButtonProps = useFilterButtonProps({state, item});

  return (
    <DeleteButton
      aria-label={t('Remove logic operator: %s', token.text)}
      onClick={() => {
        dispatch({type: 'DELETE_TOKEN', token});
      }}
      disabled={disabled}
      {...filterButtonProps}
    >
      <IconClose size="xs" />
    </DeleteButton>
  );
}

const LOGIC_OPERATOR_OPTIONS = [
  {value: 'AND', label: 'AND'},
  {value: 'OR', label: 'OR'},
];

export function SearchQueryBuilderBoolean({
  item,
  state,
  token,
}: SearchQueryBuilderBooleanProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [filterMenuOpen, setFilterMenuOpen] = useState(false);
  const {dispatch} = useSearchQueryBuilderState();
  const {disabled} = useSearchQueryBuilderConfig();
  const {rowProps, gridCellProps} = useQueryBuilderGridItem(item, state, ref);
  const {focusWithinProps} = useFocusWithin({});
  const filterButtonProps = useFilterButtonProps({state, item});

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
    tabIndex: item.key === state.selectionManager.focusedKey ? 0 : -1,
    onKeyDown,
  });

  // sending this to uppercase to match the options as `and` and `or` are also valid
  // values for the boolean operator
  const tokenText = token.text.toUpperCase();

  const tokenHasError = 'invalid' in token && defined(token.invalid);
  const tokenHasWarning = 'warning' in token && defined(token.warning);

  return (
    <InvalidTokenTooltip
      token={token}
      state={state}
      item={item}
      forceVisible={filterMenuOpen ? false : undefined}
    >
      <Chip.Root
        ref={ref}
        size="sm"
        focus="manual"
        state={tokenHasWarning ? 'warning' : tokenHasError ? 'invalid' : undefined}
        aria-label={token.text}
        aria-invalid={tokenHasError}
        {...modifiedRowProps}
      >
        <Chip.Operator
          render={renderGridCell(
            gridCellProps,
            <CompactSelect
              disabled={disabled}
              size="sm"
              value={tokenText}
              options={LOGIC_OPERATOR_OPTIONS}
              trigger={triggerProps => {
                return (
                  // @ts-expect-error we don't allow arbitrary buttons as triggers
                  <OpButton
                    disabled={disabled}
                    aria-label={t('Edit logic operator: %s', tokenText)}
                    {...mergeProps(triggerProps, filterButtonProps, focusWithinProps)}
                  >
                    {tokenText}
                  </OpButton>
                );
              }}
              onOpenChange={setFilterMenuOpen}
              onChange={option => {
                dispatch({type: 'UPDATE_LOGIC_OPERATOR', token, value: option.value});
              }}
            />
          )}
        />
        <Chip.Dismiss
          render={renderGridCell(
            gridCellProps,
            <FilterDelete token={token} state={state} item={item} />
          )}
        />
      </Chip.Root>
    </InvalidTokenTooltip>
  );
}

const OpButton = styled(UnstyledButton)`
  height: 100%;
  color: inherit;
`;

const DeleteButton = styled(UnstyledButton)`
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  color: inherit;
`;
