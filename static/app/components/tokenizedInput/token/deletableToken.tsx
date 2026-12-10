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
      data-deletable-token
    >
      {children}
      <HoverFocusBorder>
        <FloatingCloseButton
          {...gridCellProps}
          tabIndex={-1}
          aria-label={t('Delete %s', label)}
          onClick={onDelete}
        >
          <InteractionStateLayer />
          <IconClose legacySize="10px" />
        </FloatingCloseButton>
      </HoverFocusBorder>
    </Wrapper>
  );
}

const FloatingCloseButton = styled('button')`
  background: ${p => p.theme.tokens.background.primary};
  outline: none;
  user-select: none;
  padding: 0;
  border: none;
  color: ${p => p.theme.tokens.content.secondary};
  border-radius: 0 0 2px 2px;
  /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
  box-shadow: 0 -1px 0 0 ${p => p.theme.tokens.border.secondary};
  display: flex;
  align-items: center;
  justify-content: center;
  position: absolute;
  bottom: 0;
  height: 14px;
  width: 100%;

  &:focus,
  &:hover {
    outline: none;
    border: none;
    background: ${p => p.theme.tokens.background.primary};
  }

  &:focus-visible {
    box-shadow: 0 0 0 1px ${p => p.theme.tokens.focus.default};
  }
`;

const Wrapper = styled('div')`
  position: relative;
  height: 24px;
  border-radius: 2px;
  display: flex;
  align-items: center;
  justify-content: center;
  width: fit-content;

  &:focus {
    outline: none;
  }

  &[aria-selected='true'] {
    background-color: ${p => p.theme.colors.gray100};
  }

  &[aria-invalid='true'] {
    color: ${p => p.theme.colors.red500};
  }

  /* Need to hide visually but keep focusable */
  &:not(:hover):not(:focus-within) {
    color: ${p => p.theme.tokens.content.secondary};

    &[aria-invalid='true'] {
      color: ${p => p.theme.colors.red500};
    }

    ${FloatingCloseButton} {
      ${p => p.theme.visuallyHidden}
    }
  }
`;

const HoverFocusBorder = styled('div')`
  position: absolute;
  top: -4px;
  bottom: -4px;
  left: 50%;
  transform: translateX(-50%);
  border-radius: 2px;
  min-width: 14px;
  width: calc(100% + 4px);

  [data-deletable-token]:hover > &,
  [data-deletable-token]:focus-within > & {
    bottom: -14px;
    z-index: 1;
  }

  &:focus-within,
  &:hover {
    box-shadow: 0 0 0 1px ${p => p.theme.tokens.focus.default};
  }
`;
