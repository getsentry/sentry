import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  type FocusEvent,
  type KeyboardEvent,
} from 'react';

import {Container} from '@sentry/scraps/layout';

import {ArithmeticBuilder} from 'sentry/components/arithmeticBuilder';
import {Expression} from 'sentry/components/arithmeticBuilder/expression';

import {extractReferenceLabels, resolveExpression, unresolveExpression} from './utils';

/**
 * A component that takes an equation in full resolved form and allows
 * the user to edit it using "references" to refer to the different components
 * of the equation.
 *
 * The references are used to resolve the equation into a format that is
 * compatible with our querying endpoints.
 */
export function EquationBuilder({
  expression,
  referenceMap,
  handleExpressionChange,
  onReferenceLabelsChange,
  disabled,
  storedInternalExpression,
}: {
  expression: string;
  handleExpressionChange: (resolved: Expression, internalText: string) => void;
  disabled?: boolean;
  onReferenceLabelsChange?: (labels: string[]) => void;
  referenceMap?: Record<string, string>;
  storedInternalExpression?: string;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const commitOnEditRef = useRef(false);
  const pendingExpressionRef = useRef<Expression | null>(null);
  const references = useMemo(
    () => new Set(Object.keys(referenceMap ?? {})),
    [referenceMap]
  );

  const internalExpression =
    storedInternalExpression ?? unresolveExpression(expression, referenceMap);

  // Report which labels this equation references after unresolving.
  // Cleans up on unmount so deleted equations don't block metric deletion.
  useEffect(() => {
    const expr = new Expression(internalExpression, references);
    onReferenceLabelsChange?.(extractReferenceLabels(expr));
    return () => {
      onReferenceLabelsChange?.([]);
    };
  }, [internalExpression, references, onReferenceLabelsChange]);

  const commitPendingExpression = useCallback(() => {
    const pendingExpression = pendingExpressionRef.current;
    if (!pendingExpression) {
      return;
    }

    pendingExpressionRef.current = null;
    handleExpressionChange(
      resolveExpression(pendingExpression, referenceMap),
      pendingExpression.text
    );
  }, [handleExpressionChange, referenceMap]);

  const handleInternalExpressionChange = useCallback(
    (newExpression: Expression) => {
      pendingExpressionRef.current = newExpression;

      if (commitOnEditRef.current) {
        commitPendingExpression();
        return;
      }

      // Some edits happen after a blur or unmount the focused token without firing one.
      window.setTimeout(() => {
        const container = containerRef.current;
        if (container && !container.contains(document.activeElement)) {
          commitPendingExpression();
        }
      });
    },
    [commitPendingExpression]
  );

  const handleBlur = (event: FocusEvent<HTMLDivElement>) => {
    if (
      event.relatedTarget instanceof Node &&
      event.currentTarget.contains(event.relatedTarget)
    ) {
      return;
    }

    commitPendingExpression();
  };

  // Enter can implicitly submit a surrounding form, and token handlers stop its propagation.
  const handleKeyDownCapture = (event: KeyboardEvent<HTMLDivElement>) => {
    if (
      event.key !== 'Enter' ||
      (event.target instanceof Element &&
        event.target.hasAttribute('aria-activedescendant'))
    ) {
      return;
    }

    commitOnEditRef.current = true;
    window.setTimeout(() => {
      commitOnEditRef.current = false;
    });
  };

  return (
    <Container
      ref={containerRef}
      display="contents"
      onBlur={handleBlur}
      onKeyDownCapture={handleKeyDownCapture}
    >
      <ArithmeticBuilder
        aggregations={[]}
        expression={internalExpression}
        functionArguments={[]}
        getFieldDefinition={() => null}
        references={references}
        setExpression={handleInternalExpressionChange}
        disabled={disabled}
      />
    </Container>
  );
}
