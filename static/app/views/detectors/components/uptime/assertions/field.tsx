import type {FormFieldProps} from 'sentry/components/forms/formField';
import {FormField} from 'sentry/components/forms/formField';
import {uniqueId} from 'sentry/utils/guid';
import {resolveErroredAssertionOp} from 'sentry/views/detectors/components/uptime/formErrors';
import {usePreviewCheckResult} from 'sentry/views/detectors/components/uptime/previewCheckContext';
import {
  UptimeComparisonType,
  UptimeOpType,
  type UptimeAndOp,
  type UptimeAssertion,
  type UptimeOp,
} from 'sentry/views/detectors/components/uptime/types';

import {AssertionOpGroup} from './opGroup';

/**
 * Recursively normalizes assertion values to ensure they are valid before submission.
 * Handles NaN values (from cleared inputs) and clamps to valid HTTP status code range.
 */
export function normalizeAssertion(op: UptimeOp): UptimeOp {
  switch (op.op) {
    case UptimeOpType.STATUS_CODE_CHECK:
      return {
        ...op,
        // Default to 200 if NaN (e.g., user cleared input and submitted without blur)
        value: isNaN(op.value) ? 200 : Math.max(100, Math.min(599, op.value)),
      };
    case UptimeOpType.AND:
    case UptimeOpType.OR:
      return {...op, children: op.children.map(normalizeAssertion)};
    case UptimeOpType.NOT:
      return {...op, operand: normalizeAssertion(op.operand)};
    default:
      return op;
  }
}

/**
 * Creates an empty assertion root with no children.
 * Used when editing monitors that have no assertions - empty children signals
 * "edit with no assertions" vs the default assertions for new monitors.
 */
export function createEmptyAssertionRoot(): UptimeAndOp {
  return {op: UptimeOpType.AND, id: uniqueId(), children: []};
}

/**
 * Creates a default assertion root that validates 2xx status codes (>199 AND <300)
 */
export function createDefaultAssertionRoot(): UptimeAndOp {
  return {
    op: UptimeOpType.AND,
    id: uniqueId(),
    children: [
      {
        op: UptimeOpType.STATUS_CODE_CHECK,
        id: uniqueId(),
        operator: {cmp: UptimeComparisonType.GREATER_THAN},
        value: 199,
      },
      {
        op: UptimeOpType.STATUS_CODE_CHECK,
        id: uniqueId(),
        operator: {cmp: UptimeComparisonType.LESS_THAN},
        value: 300,
      },
    ],
  };
}

export function UptimeAssertionsControl({
  onChange,
  value,
}: {
  onChange: (value: UptimeAssertion) => void;
  value: UptimeAssertion | null;
}) {
  const previewCheckResult = usePreviewCheckResult();

  if (!value?.root) {
    return null;
  }

  const rootOp: UptimeAndOp = value.root;
  const erroredOp = resolveErroredAssertionOp(previewCheckResult, rootOp) ?? undefined;

  return (
    <AssertionOpGroup
      root
      value={rootOp}
      erroredOp={erroredOp}
      onChange={op => {
        if (op.op === UptimeOpType.AND) {
          previewCheckResult?.resetPreviewCheckResult();
          onChange({root: op});
        }
      }}
    />
  );
}

export function getNormalizedUptimeAssertion(
  assertion: UptimeAssertion | null
): UptimeAssertion | null {
  if (!assertion?.root?.children.length) {
    return null;
  }
  const {root} = assertion;
  return {root: {...root, children: root.children.map(normalizeAssertion)}};
}

export function UptimeAssertionsField(props: Omit<FormFieldProps, 'children'>) {
  return (
    <FormField
      defaultValue={{root: createDefaultAssertionRoot()}}
      {...props}
      flexibleControlStateSize
      getValue={getNormalizedUptimeAssertion}
    >
      {({onBlur, onChange, value}) => (
        <UptimeAssertionsControl
          value={value}
          onChange={nextValue => {
            onChange(nextValue, {});
            onBlur(nextValue, {});
          }}
        />
      )}
    </FormField>
  );
}
