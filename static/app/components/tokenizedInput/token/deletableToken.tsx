import type {KeyboardEvent, MouseEvent} from 'react';
import {useCallback, useRef} from 'react';
import styled from '@emotion/styled';
import type {ListState} from '@react-stately/list';
import type {Node} from '@react-types/shared';
import {IconClose} from '@sentry/icons/close';

import {InteractionStateLayer} from 'sentry/components/interactionStateLayer';
import {useGridListItem} from 'sentry/components/tokenizedInput/grid/useGridListItem';
import {focusTarget} from 'sentry/components/tokenizedInput/grid/utils';
import {t} from 'sentry/locale';

import {shiftFocusToChild} from './utils';

interface DeletableTokenProps<T> {
  children: React.ReactNode;
  item: Node<T>;
  label: string;
  onDelete: (evt: KeyboardEvent<HTMLDivElement> | MouseEvent<HTMLButtonElement>) => void;
  state: ListState<T>;
}

export function DeletableToken<T>({
  children,
  label,
  item,
  onDelete,
  state,
}: DeletableTokenProps<T>) {
  const ref = useRef<HTMLDivElement>(null);
  const {rowProps, gridCellProps} = useGridListItem({item, ref, state, focusable: true});

  const onKeyDownCapture = useCallback(
    (evt: KeyboardEvent<HTMLInputElement>) => {
      if (evt.key === 'ArrowLeft') {
        focusTarget(state, state.collection.getKeyBefore(item.key));
        return;
      }

      if (evt.key === 'ArrowRight') {
        focusTarget(state, state.collection.getKeyAfter(item.key));
        return;
      }
    },
    [state, item]
  );

  const handleOnKeyDown = useCallback(
    (evt: KeyboardEvent<HTMLDivElement>) => {
      if (evt.key === 'Backspace' || evt.key === 'Delete') {
        onDelete?.(evt);
      }
    },
    [onDelete]
  );

  const handleOnClick = useCallback(
    (evt: MouseEvent<HTMLDivElement>) => {
      evt.stopPropagation();
      shiftFocusToChild(evt.currentTarget, item, state);
    },
    [item, state]
  );

  return (
    <Wrapper
      {...rowProps}
      onClick={handleOnClick}
      onKeyDown={handleOnKeyDown}
      onKeyDownCapture={onKeyDownCapture}
      aria-invalid={false} // TODO: handle invalid state
      ref={ref}
    >
      {children}
      <CloseButton
        {...gridCellProps}
        tabIndex={-1}
        aria-label={t('Delete %s', label)}
        onClick={onDelete}
      >
        <InteractionStateLayer />
        <IconClose legacySize="8px" />
      </CloseButton>
    </Wrapper>
  );
}

const CloseButton = styled('button')`
  position: relative;
  display: flex;
  align-items: center;
  height: 100%;
  padding: 0 ${p => p.theme.space.xs};
  background: none;
  border: none;
  outline: none;
  user-select: none;
  color: ${p => p.theme.tokens.content.secondary};
`;

const Wrapper = styled('div')`
  position: relative;
  display: flex;
  align-items: center;
  width: fit-content;
  height: 24px;
  padding-left: ${p => p.theme.space.xs};
  border: 1px solid ${p => p.theme.tokens.border.secondary};
  border-radius: ${p => p.theme.radius.md};
  overflow: hidden;

  &:focus {
    outline: none;
  }

  &:focus-within {
    border-color: ${p => p.theme.tokens.focus.default};
  }

  &[aria-selected='true'] {
    background-color: ${p => p.theme.colors.gray100};
  }

  &[aria-invalid='true'] {
    color: ${p => p.theme.colors.red500};
  }

  &:not(:hover):not(:focus-within) {
    color: ${p => p.theme.tokens.content.secondary};

    &[aria-invalid='true'] {
      color: ${p => p.theme.colors.red500};
    }
  }
`;
