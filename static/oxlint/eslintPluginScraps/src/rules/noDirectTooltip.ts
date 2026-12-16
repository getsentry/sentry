import {defineRule} from '@oxlint/plugins';

import {createImportTracker} from '../ast/tracker/imports.ts';

const TOOLTIP_SOURCE = '@sentry/scraps/tooltip';

export const noDirectTooltip = defineRule({
  meta: {
    type: 'suggestion',
    docs: {
      description:
        "Disallow rendering or styling <Tooltip> from '@sentry/scraps/tooltip' outside of Scraps.",
    },
    schema: [],
    messages: {
      forbidden:
        "Do not render <Tooltip> directly. Use the component's `tooltipProps` (Button, LinkButton, Checkbox, Tabs, FeatureBadge, ...), <InfoTip>, or <InfoText> from '@sentry/scraps/info'.",
    },
  },

  create(context) {
    const importTracker = createImportTracker(context);

    return {
      JSXOpeningElement(node) {
        if (importTracker.is(node.name, TOOLTIP_SOURCE, 'Tooltip')) {
          context.report({node: node.name, messageId: 'forbidden'});
        }
      },
      CallExpression(node) {
        const [component] = node.arguments;
        if (
          component &&
          importTracker.is(node.callee, '@emotion/styled', 'default') &&
          importTracker.is(component, TOOLTIP_SOURCE, 'Tooltip')
        ) {
          context.report({node: component, messageId: 'forbidden'});
        }
      },
    };
  },
});
