import {useMemo} from 'react';

import {
  ArithmeticBuilder,
  VALID_REFERENCE_PATTERN,
} from 'sentry/components/arithmeticBuilder';
import type {Expression} from 'sentry/components/arithmeticBuilder/expression';
import {ExploreEquationArithmeticBuilder} from 'sentry/views/explore/components/exploreEquationArithmeticBuilder';
import type {FormulaDataset} from 'sentry/views/explore/hooks/useGetSavedFormulas';
import type {DraftParam} from 'sentry/views/explore/savedFormulas/formulaBuilder/draft';
import {
  TRACE_ITEM_DATASET_MAP,
  useParamAttributes,
} from 'sentry/views/explore/savedFormulas/formulaBuilder/referencesSection';

/**
 * An equation that can refer to the formula's params and references by name, which
 * the arithmetic builder renders as the removable tokens metric equations use. The
 * API wraps those names in `{}`, the builder works on the bare names.
 */
export function FormulaEquationInput({
  value,
  names,
  onChange,
  disabled,
  className,
}: {
  names: string[];
  onChange: (expression: string) => void;
  value: string;
  className?: string;
  disabled?: boolean;
}) {
  // Names are mid-edit while this renders, and the builder throws on one it can't
  // tokenize, so those are left as plain text until they're valid.
  const nameList = names.filter(name => VALID_REFERENCE_PATTERN.test(name)).join(',');
  const references = useMemo(
    () => new Set(nameList ? nameList.split(',') : []),
    [nameList]
  );

  return (
    <ArithmeticBuilder
      className={className}
      aggregations={[]}
      functionArguments={[]}
      getFieldDefinition={() => null}
      references={references}
      expression={value}
      setExpression={(expression: Expression) => onChange(expression.text)}
      disabled={disabled}
    />
  );
}

/**
 * The formula's own expression. Unlike calculations, it can call the dataset's
 * aggregates directly, eg. `count() + 2`, as well as refer to params and
 * references by name.
 */
export function FormulaExpressionInput({
  value,
  names,
  onChange,
  dataset,
  params,
}: {
  dataset: FormulaDataset;
  names: string[];
  onChange: (expression: string) => void;
  params: DraftParam[];
  value: string;
}) {
  const traceItemType = TRACE_ITEM_DATASET_MAP[dataset];
  const {numberTags, stringTags, booleanTags} = useParamAttributes(params, traceItemType);
  const nameList = names.filter(name => VALID_REFERENCE_PATTERN.test(name)).join(',');
  const references = useMemo(
    () => new Set(nameList ? nameList.split(',') : []),
    [nameList]
  );

  return (
    <ExploreEquationArithmeticBuilder
      expression={value}
      setExpression={expression => onChange(expression.text)}
      traceItemType={traceItemType}
      numberTags={numberTags}
      stringTags={stringTags}
      booleanTags={booleanTags}
      references={references}
      truncateArguments={false}
    />
  );
}
