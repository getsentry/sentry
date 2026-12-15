import {useLayoutEffect, useRef, useState} from 'react';
import styled from '@emotion/styled';
import {useFocusWithin} from '@react-aria/interactions';
import {mergeProps} from '@react-aria/utils';
import type {ListState} from '@react-stately/list';
import type {Node} from '@react-types/shared';

import {InteractionStateLayer} from 'sentry/components/interactionStateLayer';
import {
  useSearchQueryBuilderConfig,
  useSearchQueryBuilderState,
} from 'sentry/components/searchQueryBuilder/context';
import type {
  AggregateFilter,
  ParseResultToken,
} from 'sentry/components/searchSyntax/parser';
import {getKeyLabel} from 'sentry/components/searchSyntax/utils';
import {t} from 'sentry/locale';

import {AggregateKeyVisual, Parameters} from './aggregateKeyVisual';
import {SearchQueryBuilderConditionalAggregateParameters} from './conditionalAggregateParameters';
import {SearchQueryBuilderParametersCombobox} from './parametersCombobox';
import {UnstyledButton} from './unstyledButton';
import {useFilterButtonProps} from './useFilterButtonProps';
import {getAggregateArgTexts, hasSearchFilterParameter} from './utils';

type AggregateKeyProps = {
  filterRef: React.RefObject<HTMLDivElement | null>;
  item: Node<ParseResultToken>;
  onActiveChange: (active: boolean) => void;
  state: ListState<ParseResultToken>;
  token: AggregateFilter;
};

export function AggregateKey({
  item,
  state,
  token,
  onActiveChange,
  filterRef,
}: AggregateKeyProps) {
  const ref = useRef<HTMLDivElement>(null);
  const {dispatch, focusOverride} = useSearchQueryBuilderState();
  const {disabled, getFieldDefinition} = useSearchQueryBuilderConfig();

  const [isEditing, setIsEditing] = useState(false);

  // Enters edit mode when focusOverride is set to this item
  useLayoutEffect(() => {
    if (
      !isEditing &&
      focusOverride?.itemKey === item.key &&
      focusOverride.part === 'key'
    ) {
      // oxlint-disable-next-line react/set-state-in-effect
      setIsEditing(true);
      onActiveChange(true);
      dispatch({type: 'RESET_FOCUS_OVERRIDE'});
    }
  }, [dispatch, focusOverride, isEditing, item.key, onActiveChange]);

  const {focusWithinProps} = useFocusWithin({
    onBlurWithin: () => {
      setIsEditing(false);
    },
  });

  const filterButtonProps = useFilterButtonProps({state, item});

  const fnName = getKeyLabel(token.key);

  if (isEditing) {
    const definition = getFieldDefinition(token.key.name.text, {
      aggregateArgs: getAggregateArgTexts(token),
    });
    const onDelete = () => {
      filterRef.current?.focus();
      state.selectionManager.setFocusedKey(item.key);
      setIsEditing(false);
      onActiveChange(false);
    };
    const onCommit = () => {
      setIsEditing(false);
      onActiveChange(false);
      if (state.collection.getKeyAfter(item.key)) {
        state.selectionManager.setFocusedKey(state.collection.getKeyAfter(item.key));
      }
    };

    return (
      <KeyEditing ref={ref} {...mergeProps(focusWithinProps, filterButtonProps)}>
        <UnfocusedText>
          {fnName}
          {'('}
        </UnfocusedText>
        <Parameters>
          {definition && hasSearchFilterParameter(definition) ? (
            <SearchQueryBuilderConditionalAggregateParameters
              definition={definition}
              state={state}
              token={token}
              onCancel={onDelete}
              onCommit={onCommit}
            />
          ) : (
            <SearchQueryBuilderParametersCombobox
              state={state}
              token={token}
              onDelete={onDelete}
              onCommit={onCommit}
              onKeyDown={(e, {state: passedState}) => {
                // we need to force this open for aggregate filters e.g. count_if()
                if (e.key === ',') {
                  passedState.open();
                  return;
                }
              }}
            />
          )}
        </Parameters>
        <UnfocusedText>{')'}</UnfocusedText>
      </KeyEditing>
    );
  }

  return (
    <KeyButton
      aria-label={t('Edit parameters for filter: %s', fnName)}
      onClick={() => {
        setIsEditing(true);
        onActiveChange(true);
      }}
      disabled={disabled}
      {...filterButtonProps}
    >
      <InteractionStateLayer />
      <AggregateKeyVisual token={token} />
    </KeyButton>
  );
}

const KeyButton = styled(UnstyledButton)`
  padding: 0 ${p => p.theme.space['2xs']} 0 ${p => p.theme.space.xs};
  height: 100%;
  border-left: 1px solid transparent;
  border-right: 1px solid transparent;
  border-radius: ${p => p.theme.radius['2xs']} 0 0 ${p => p.theme.radius['2xs']};

  :focus {
    background-color: ${p => p.theme.colors.gray100};
    border-right: 1px solid ${p => p.theme.tokens.border.secondary};
    border-left: 1px solid ${p => p.theme.tokens.border.secondary};
  }
`;

const UnfocusedText = styled('span')`
  color: ${p => p.theme.tokens.content.secondary};
`;

const KeyEditing = styled('div')`
  padding: 0 ${p => p.theme.space['2xs']} 0 ${p => p.theme.space.xs};
  max-width: 100%;
  display: flex;
  align-items: center;

  border-left: 1px solid transparent;
  border-right: 1px solid transparent;

  :focus-within {
    ${Parameters} {
      background-color: ${p => p.theme.tokens.background.transparent.accent.muted};
      height: 100%;
    }
  }
`;
