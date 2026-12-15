import {useCallback, useRef, useState} from 'react';
import styled from '@emotion/styled';
import {useFocusWithin} from '@react-aria/interactions';
import {mergeProps} from '@react-aria/utils';
import type {ListState} from '@react-stately/list';
import type {Node} from '@react-types/shared';

import {useSearchQueryBuilderConfig} from 'sentry/components/searchQueryBuilder/context';
import {
  Token,
  type ParseResultToken,
  type TokenResult,
} from 'sentry/components/searchSyntax/parser';
import {getKeyLabel, getKeyName} from 'sentry/components/searchSyntax/utils';
import {t} from 'sentry/locale';
import {middleEllipsis} from 'sentry/utils/string/middleEllipsis';

import {FilterKeyCombobox} from './filterKeyCombobox';
import {FilterKeyDetailsTooltip} from './filterKeyDetailsTooltip';
import {UnstyledButton} from './unstyledButton';
import {useEditingMinWidth} from './useEditingMinWidth';
import {useFilterButtonProps} from './useFilterButtonProps';

type FilterKeyProps = {
  item: Node<ParseResultToken>;
  onActiveChange: (active: boolean) => void;
  state: ListState<ParseResultToken>;
  token: TokenResult<Token.FILTER>;
};

export function FilterKey({item, state, token, onActiveChange}: FilterKeyProps) {
  const ref = useRef<HTMLDivElement>(null);
  const {disabled} = useSearchQueryBuilderConfig();

  const [isEditing, setIsEditing] = useState(false);
  const editingWidth = useEditingMinWidth<HTMLButtonElement>();

  const {focusWithinProps} = useFocusWithin({
    onBlurWithin: () => {
      setIsEditing(false);
      onActiveChange(false);
    },
  });

  const filterButtonProps = useFilterButtonProps({state, item});

  const onCommit = useCallback(() => {
    setIsEditing(false);
    onActiveChange(false);
    if (state.collection.getKeyAfter(item.key)) {
      state.selectionManager.setFocusedKey(state.collection.getKeyAfter(item.key));
    }
  }, [item.key, onActiveChange, state.collection, state.selectionManager]);

  if (isEditing) {
    return (
      <KeyEditing
        ref={ref}
        style={{minWidth: editingWidth.minWidth}}
        {...mergeProps(focusWithinProps, filterButtonProps)}
      >
        <FilterKeyCombobox item={item} token={token} onCommit={onCommit} />
      </KeyEditing>
    );
  }

  return (
    <FilterKeyDetailsTooltip
      keyName={
        token.key.type === Token.KEY_EXPLICIT_TAG ? token.key.text : getKeyName(token.key)
      }
      skipWrapper
    >
      <KeyButton
        ref={editingWidth.ref}
        aria-label={t('Edit key for filter: %s', getKeyName(token.key))}
        onClick={() => {
          editingWidth.capture();
          setIsEditing(true);
          onActiveChange(true);
        }}
        disabled={disabled}
        {...filterButtonProps}
      >
        {/* Filter keys have no expected format, so we attempt to split by whitespace, dash, colon, and underscores. */}
        {middleEllipsis(getKeyLabel(token.key), 40, /[\s-_:]/)}
      </KeyButton>
    </FilterKeyDetailsTooltip>
  );
}

const KeyButton = styled(UnstyledButton)`
  color: inherit;
  width: 100%;
  max-width: 400px;
`;

const KeyEditing = styled('div')`
  max-width: 100%;
`;
