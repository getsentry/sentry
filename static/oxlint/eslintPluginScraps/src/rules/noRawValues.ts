import {defineRule} from '@oxlint/plugins';

import {createStyleVisitors, shouldAnalyze} from '../ast/extractor/index.ts';
import {splitCssValue} from '../ast/utils/splitCssValue.ts';
import {getRawValueScale} from '../config/rawValues.ts';

export const noRawValues = defineRule({
  meta: {
    type: 'suggestion',
    docs: {
      description:
        'Disallow hardcoded colors, spacing, radii, and typography values that have a theme token scale',
    },
    schema: [],
    messages: {
      forbidden:
        '`{{value}}` is a hardcoded `{{property}}` value. Use a `{{theme}}` token.',
    },
  },
  create(context) {
    if (!shouldAnalyze(context)) {
      return {};
    }

    return createStyleVisitors(context, {
      staticValue: (property, {node, start, value}) => {
        const scale = getRawValueScale(property);
        if (!scale) {
          return;
        }
        for (const component of splitCssValue(value)) {
          if (!scale.matches(component.text)) {
            continue;
          }
          const offset = start + component.index;
          context.report({
            node,
            loc: {
              start: context.sourceCode.getLocFromIndex(offset),
              end: context.sourceCode.getLocFromIndex(offset + component.text.length),
            },
            messageId: 'forbidden',
            data: {value: component.text, property, theme: scale.theme},
          });
        }
      },
    });
  },
});
