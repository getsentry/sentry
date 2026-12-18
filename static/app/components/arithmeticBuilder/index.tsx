import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {useFocusWithin} from '@react-aria/interactions';

import {Input} from '@sentry/scraps/input';
import {PanelProvider} from '@sentry/scraps/panelProvider';

import type {GetTagValues} from 'sentry/components/searchQueryBuilder';
import {
  ComboBoxLayoutContext,
  type ComboBoxMenuPresentation,
} from 'sentry/components/tokenizedInput/token/comboBoxLayout';
export type {ComboBoxMenuPresentation} from 'sentry/components/tokenizedInput/token/comboBoxLayout';
import {QueryBuilderPanel} from 'sentry/components/tokenizedInput/token/queryBuilderPanel';
import type {FieldDefinition} from 'sentry/utils/fields';
import {FieldKind} from 'sentry/utils/fields/types';

import {TokenGrid} from './token/grid';
import {useArithmeticBuilderAction, type ArithmeticBuilderAction} from './action';
import {ArithmeticBuilderContext} from './context';
import type {Expression} from './expression';
import type {FunctionArgument} from './types';

interface ArithmeticBuilderProps {
  aggregations: string[];
  expression: string;
  functionArguments: FunctionArgument[];
  getFieldDefinition: (
    key: string,
    attributeTexts?: readonly string[]
  ) => FieldDefinition | null;
  className?: string;
  'data-test-id'?: string;
  disabled?: boolean;
  /**
   * Fetches tag values for `_if` combinator filter arguments in equations.
   */
  getFilterTagValues?: GetTagValues;
  /**
   * This is used when a user types in a search key and submits the token.
   * The submission happens when the user types a colon or presses enter.
   * When this happens, this function is used to try to map the user input
   * to a known column.
   */
  getSuggestedKey?: (key: string) => string | null;
  /**
   * Render the equation input and suggestions together in one panel,
   * matching SearchQueryBuilder's `menuPresentation="panel"`.
   */
  menuPresentation?: ComboBoxMenuPresentation;
  onCommit?: (expression: Expression) => void;
  /**
   * When provided, the arithmetic builder will use the references to suggest
   * keys for the user instead of aggregations and function arguments.
   */
  references?: Set<string>;
  setExpression?: (expression: Expression) => void;
  /**
   * Caps function argument inputs to a narrow width with an ellipsis, for
   * builders rendered in constrained spaces like sidebars.
   */
  truncateArguments?: boolean;
}

export const VALID_REFERENCE_PATTERN = /^[\w.]+$/;

export function ArithmeticBuilder({
  'data-test-id': dataTestId,
  expression,
  setExpression,
  aggregations,
  functionArguments,
  getFieldDefinition,
  getFilterTagValues,
  getSuggestedKey,
  menuPresentation = 'floating',
  onCommit,
  className,
  disabled,
  references,
  truncateArguments = true,
}: ArithmeticBuilderProps) {
  if (references) {
    for (const reference of references) {
      if (!VALID_REFERENCE_PATTERN.test(reference)) {
        throw new Error(`Invalid reference: ${reference}`);
      }
    }
  }

  const uncommittedExpressionRef = useRef<Expression | null>(null);

  const updateExpression = useCallback(
    (newExpression: Expression) => {
      uncommittedExpressionRef.current = newExpression;
      setExpression?.(newExpression);
    },
    [setExpression]
  );

  const commit = useCallback(() => {
    const uncommittedExpression = uncommittedExpressionRef.current;
    if (!uncommittedExpression) {
      return;
    }

    uncommittedExpressionRef.current = null;
    onCommit?.(uncommittedExpression);
  }, [onCommit]);

  const {state, dispatch: dispatchAction} = useArithmeticBuilderAction({
    initialExpression: expression || '',
    references,
    updateExpression,
  });

  const dispatch = useCallback(
    (action: ArithmeticBuilderAction) => {
      dispatchAction(action);
      if (action.type !== 'RESET_FOCUS_OVERRIDE' && action.commit) {
        commit();
      }
    },
    [commit, dispatchAction]
  );

  const wrapperRef = useRef<HTMLInputElement>(null);
  const {focusWithinProps} = useFocusWithin({onBlurWithin: commit});

  useEffect(() => {
    if (!state.focusOverride && !wrapperRef.current?.contains(document.activeElement)) {
      commit();
    }
  });

  const panelRef = useRef<HTMLDivElement>(null);
  const [menuContainer, setMenuContainer] = useState<HTMLDivElement | null>(null);

  const contextValue = useMemo(() => {
    return {
      dispatch,
      focusOverride: state.focusOverride,
      aggregations: aggregations.filter(aggregation => {
        return getFieldDefinition(aggregation)?.kind === FieldKind.FUNCTION;
      }),
      functionArguments,
      getFieldDefinition,
      getFilterTagValues,
      getSuggestedKey,
      references,
    };
  }, [
    state,
    dispatch,
    aggregations,
    functionArguments,
    getFieldDefinition,
    getFilterTagValues,
    getSuggestedKey,
    references,
  ]);

  const layoutValue = useMemo(
    () => ({
      menuPresentation,
      panelRef,
      portalTarget: menuPresentation === 'panel' ? menuContainer : null,
    }),
    [menuContainer, menuPresentation]
  );

  const builder = (
    <PanelProvider>
      <ComboBoxLayoutContext value={layoutValue}>
        <ArithmeticBuilderContext value={contextValue}>
          <Wrapper
            {...focusWithinProps}
            ref={wrapperRef}
            className={className}
            aria-disabled={disabled}
            data-test-id={dataTestId ?? 'arithmetic-builder'}
            data-truncate-arguments={truncateArguments}
            state={state.expression.isValid ? 'valid' : 'invalid'}
            disabled={disabled}
          >
            <TokenGrid tokens={state.expression.tokens} />
          </Wrapper>
        </ArithmeticBuilderContext>
      </ComboBoxLayoutContext>
    </PanelProvider>
  );

  if (menuPresentation !== 'panel') {
    return builder;
  }

  return (
    <QueryBuilderPanel
      ref={panelRef}
      data-test-id="arithmetic-builder-panel"
      onMenuContainerRef={setMenuContainer}
    >
      {builder}
    </QueryBuilderPanel>
  );
}

const Wrapper = styled(Input.withComponent('div'))<{state: 'valid' | 'invalid'}>`
  min-height: ${p => p.theme.form.md.minHeight};
  padding: 0;
  height: auto;
  width: 100%;
  min-width: 0;
  max-width: 100%;
  position: relative;
  font-size: ${p => p.theme.font.size.md};
  cursor: text;

  ${p =>
    p.disabled &&
    css`
      pointer-events: none;
    `}

  ${p =>
    p.state === 'valid'
      ? css`
          :focus-within {
            border: 1px solid ${p.theme.tokens.focus.default};
            box-shadow: 0 0 0 1px ${p.theme.tokens.focus.default};
          }
        `
      : p.state === 'invalid'
        ? css`
            :focus-within {
              border: 1px solid ${p.theme.tokens.focus.invalid};
              box-shadow: 0 0 0 1px ${p.theme.tokens.focus.invalid};
            }
          `
        : ''}
`;
