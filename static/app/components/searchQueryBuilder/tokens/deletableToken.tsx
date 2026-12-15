import type React from 'react';
import {useRef} from 'react';
import {mergeProps} from '@react-aria/utils';
import type {ListState} from '@react-stately/list';
import type {Node} from '@react-types/shared';
import {IconClose} from '@sentry/icons/close';

import {InteractionStateLayer} from 'sentry/components/interactionStateLayer';
import {useSearchQueryBuilderState} from 'sentry/components/searchQueryBuilder/context';
import {useQueryBuilderGridItem} from 'sentry/components/searchQueryBuilder/hooks/useQueryBuilderGridItem';
import type {
  InvalidReason,
  ParseResultToken,
} from 'sentry/components/searchSyntax/parser';
import {
  DeletableTokenCloseButton,
  DeletableTokenHoverFocusBorder,
  DeletableTokenWrapper,
} from 'sentry/components/tokenizedInput/token/deletableToken';
import {t} from 'sentry/locale';

import {InvalidTokenTooltip} from './invalidTokenTooltip';
import {shiftFocusToChild, useShiftFocusToChild} from './utils';

type DeletableTokenProps = {
  children: React.ReactNode;
  item: Node<ParseResultToken>;
  label: string;
  state: ListState<ParseResultToken>;
  token: ParseResultToken;
  invalid?: {type: InvalidReason; reason?: string} | null;
};

export function DeletableToken({
  item,
  state,
  token,
  label,
  children,
  invalid,
}: DeletableTokenProps) {
  const ref = useRef<HTMLDivElement>(null);
  const {dispatch} = useSearchQueryBuilderState();
  const {rowProps, gridCellProps} = useQueryBuilderGridItem(item, state, ref);
  const {shiftFocusProps} = useShiftFocusToChild(item, state);

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Backspace' || e.key === 'Delete') {
      e.preventDefault();
      e.stopPropagation();
      dispatch({type: 'DELETE_TOKEN', token});
    }
  };

  const onClick = (e: React.MouseEvent<HTMLDivElement>) => {
    e.stopPropagation();
    shiftFocusToChild(e.currentTarget, item, state);
  };

  const isInvalid = Boolean(invalid);

  return (
    <DeletableTokenWrapper
      {...mergeProps(rowProps, shiftFocusProps, {onKeyDown, onClick})}
      aria-invalid={isInvalid}
      ref={ref}
    >
      {children}
      <InvalidTokenTooltip token={token} state={state} item={item}>
        <DeletableTokenHoverFocusBorder>
          <DeletableTokenCloseButton
            {...gridCellProps}
            tabIndex={-1}
            aria-label={t('Delete %s', label)}
            onClick={e => {
              e.stopPropagation();
              dispatch({type: 'DELETE_TOKEN', token});
            }}
          >
            <InteractionStateLayer />
            <IconClose legacySize="10px" />
          </DeletableTokenCloseButton>
        </DeletableTokenHoverFocusBorder>
      </InvalidTokenTooltip>
    </DeletableTokenWrapper>
  );
}
