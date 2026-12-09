import type {KeyboardEvent} from 'react';
import {useCallback} from 'react';
import styled from '@emotion/styled';
import type {ListState} from '@react-stately/list';
import type {Node} from '@react-types/shared';
import {IconClose} from '@sentry/icons/close';

import {useArithmeticBuilder} from 'sentry/components/arithmeticBuilder/context';
import type {Token} from 'sentry/components/arithmeticBuilder/token';
import {InteractionStateLayer} from 'sentry/components/interactionStateLayer';
import {focusTarget} from 'sentry/components/tokenizedInput/grid/utils';
import {defined} from 'sentry/utils/defined';

import {useDeleteToken} from './deletableToken';

interface DeleteButtonProps {
  item: Node<Token>;
  state: ListState<Token>;
  token: Token;
  focusOverrideKey?: string | null;
  label?: string;
}

export function DeleteButton({
  item,
  state,
  token,
  focusOverrideKey,
  label,
}: DeleteButtonProps) {
  const {dispatch} = useArithmeticBuilder();
  const deleteToken = useDeleteToken({item, state, token});

  const onClick = useCallback(() => {
    dispatch({
      type: 'DELETE_TOKEN',
      token,
      focusOverride: defined(focusOverrideKey) ? {itemKey: focusOverrideKey} : undefined,
    });
  }, [dispatch, token, focusOverrideKey]);

  const onKeyDown = useCallback(
    (evt: KeyboardEvent<HTMLButtonElement>) => {
      if (evt.key === 'Backspace' || evt.key === 'Delete') {
        deleteToken(evt);
        return;
      }

      if (evt.key === 'ArrowLeft') {
        focusTarget(state, state.collection.getKeyBefore(item.key));
        return;
      }

      if (evt.key === 'ArrowRight') {
        focusTarget(state, state.collection.getKeyAfter(item.key));
      }
    },
    [deleteToken, item, state]
  );

  return (
    <StyledDeleteButton
      aria-label={label}
      data-delete-token
      onClick={onClick}
      onKeyDown={onKeyDown}
    >
      <InteractionStateLayer />
      <IconClose legacySize="8px" />
    </StyledDeleteButton>
  );
}

export function focusDeleteButton(row: Element | null | undefined) {
  row?.querySelector<HTMLButtonElement>('[data-delete-token]')?.focus();
}

const StyledDeleteButton = styled('button')`
  background: none;
  border: none;
  color: ${p => p.theme.tokens.content.secondary};
  outline: none;
  user-select: none;
  padding-right: ${p => p.theme.space.xs};

  :focus {
    background-color: ${p => p.theme.colors.gray100};
    border-left: 1px solid ${p => p.theme.tokens.border.secondary};
    outline: none;
  }
`;
