import {defineRule} from '@oxlint/plugins';

import {createStyleVisitors, shouldAnalyze} from '../ast/extractor/index.ts';
import {splitCssValue} from '../ast/utils/splitCssValue.ts';
import {getRawValueScale} from '../config/rawValues.ts';
import {findMatchingTokens} from '../config/themeTokens.ts';

/** `space.2xl` → `p.theme.space['2xl']` */
function themeAccess(path: string): string {
  return path
    .split('.')
    .reduce(
      (access, key) =>
        /^[a-z_$][\w$]*$/i.test(key) ? `${access}.${key}` : `${access}['${key}']`,
      'p.theme'
    );
}

export const preferTokens = defineRule({
  meta: {
    type: 'suggestion',
    docs: {description: 'Prefer theme tokens over hardcoded values that match a token'},
    hasSuggestions: true,
    schema: [],
    messages: {
      useToken: '`{{value}}` matches the theme token {{tokens}}. Use the token instead.',
      replaceWithToken: 'Replace `{{value}}` with `{{replacement}}`.',
    },
  },
  create(context) {
    if (!shouldAnalyze(context)) {
      return {};
    }

    return createStyleVisitors(context, {
      staticValue: (property, {kind, node, start, value}) => {
        const scale = getRawValueScale(property);
        if (!scale) {
          return;
        }
        for (const component of splitCssValue(value)) {
          if (!scale.matches(component.text)) {
            continue;
          }
          const paths = findMatchingTokens(property, component.text);
          if (paths.length === 0) {
            continue;
          }
          const range: [number, number] = [
            start + component.index,
            start + component.index + component.text.length,
          ];
          context.report({
            node,
            loc: {
              start: context.sourceCode.getLocFromIndex(range[0]),
              end: context.sourceCode.getLocFromIndex(range[1]),
            },
            messageId: 'useToken',
            data: {
              value: component.text,
              tokens: paths.map(path => `\`theme.${path}\``).join(' or '),
            },
            // Only styled templates call interpolated functions with the theme.
            suggest:
              kind === 'element' || kind === 'component'
                ? paths.map(path => {
                    const replacement = `\${p => ${themeAccess(path)}}`;
                    return {
                      messageId: 'replaceWithToken',
                      data: {value: component.text, replacement},
                      fix: fixer => fixer.replaceTextRange(range, replacement),
                    };
                  })
                : [],
          });
        }
      },
    });
  },
});
