import {getAttributeValue} from 'sentry/utils/fields/getAttributeValue';

import {getSpanDuration} from './spanMetrics';
import {getSpanCategory, getSpanSentryGroupValue} from './utils';

/** The evidence the slow-query pane needs, independent of its storage format. */
export interface SlowDBQuerySpan {
  category?: string;
  codeFilepath?: string;
  codeFunction?: string;
  codeLineNumber?: number;
  description?: string;
  durationMs?: number;
  group?: string;
  op?: string;
}

function getCodeLocation(attributes: Parameters<typeof getAttributeValue>[0]) {
  const codeLineNumber = getAttributeValue(attributes, 'code.line.number', 'number');

  return {
    codeFilepath: getAttributeValue(attributes, 'code.file.path', 'string'),
    codeFunction: getAttributeValue(attributes, 'code.function', 'string'),
    codeLineNumber: codeLineNumber === undefined ? undefined : Number(codeLineNumber),
  };
}

export function slowDBQuerySpanFromEvent(
  span:
    | {
        data?: Record<string, unknown>;
        description?: string;
        op?: string;
        sentry_tags?: Record<string, string>;
        start_timestamp?: number;
        timestamp?: number;
      }
    | undefined
): SlowDBQuerySpan | undefined {
  if (!span) {
    return undefined;
  }

  return {
    ...getCodeLocation(span.data ?? {}),
    description: span.description,
    op: span.op,
    group: getSpanSentryGroupValue(span),
    category: getSpanCategory(span),
    durationMs: getSpanDuration(span),
  };
}
