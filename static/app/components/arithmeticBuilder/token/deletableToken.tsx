import type {KeyboardEvent, MouseEvent} from 'react';
import {useCallback} from 'react';
import type {ListState} from '@react-stately/list';
import type {Node} from '@react-types/shared';

import {useArithmeticBuilder} from 'sentry/components/arithmeticBuilder/context';
import type {Token} from 'sentry/components/arithmeticBuilder/token';
import {DeletableToken as GenericDeletableToken} from 'sentry/components/tokenizedInput/token/deletableToken';
import {defined} from 'sentry/utils/defined';

interface DeletableTokenProps {
  children: React.ReactNode;
  item: Node<Token>;
  label: string;
  state: ListState<Token>;
  token: Token;
}

export function DeletableToken({
  children,
  label,
  item,
  state,
  token,
}: DeletableTokenProps) {
  const onDelete = useDeleteToken({item, state, token});

  return (
    <GenericDeletableToken item={item} label={label} state={state} onDelete={onDelete}>
      {children}
    </GenericDeletableToken>
  );
}

interface UseDeleteTokenOptions {
  item: Node<Token>;
  state: ListState<Token>;
  token: Token;
}

export function useDeleteToken({item, state, token}: UseDeleteTokenOptions) {
  const {dispatch} = useArithmeticBuilder();

  return useCallback(
    (evt: KeyboardEvent<HTMLElement> | MouseEvent<HTMLElement>) => {
      evt.preventDefault();
      evt.stopPropagation();
      const itemKey = state.collection.getKeyBefore(item.key);
      dispatch({
        type: 'DELETE_TOKEN',
        token,
        focusOverride: defined(itemKey) ? {itemKey} : undefined,
      });
    },
    [dispatch, token, state, item]
  );
}
