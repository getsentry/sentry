import {defineRule, type ESTree} from '@oxlint/plugins';

/**
 * ESLint rule: no-legacy-colors
 *
 * Disallows the legacy `theme.colors` palette outside the Scraps theme. Its
 * colors are raw palette steps, so they don't say what an element is for and
 * don't follow the semantic tokens in `theme.tokens`.
 */

const THEME_DIR = 'static/packages/scraps/src/theme/';
const THEME_FACTORIES = new Set(['ThemeFixture', 'useTheme']);

/**
 * Whether `node` evaluates to a Sentry theme. Without type information this
 * goes by name: `theme`, `*Theme`, `*.theme`, `useTheme()`, and `ThemeFixture()`.
 */
function isTheme(node: ESTree.Node): boolean {
  switch (node.type) {
    case 'Identifier':
      return node.name === 'theme' || node.name.endsWith('Theme');
    case 'MemberExpression':
      return isNamed(node, 'theme');
    case 'CallExpression':
      return node.callee.type === 'Identifier' && THEME_FACTORIES.has(node.callee.name);
    default:
      return false;
  }
}

function isNamed(node: ESTree.MemberExpression, name: string): boolean {
  return node.computed
    ? node.property.type === 'Literal' && node.property.value === name
    : node.property.type === 'Identifier' && node.property.name === name;
}

export const noLegacyColors = defineRule({
  meta: {
    type: 'suggestion',
    docs: {description: 'Disallow the legacy `theme.colors` palette.'},
    schema: [],
    messages: {
      forbidden:
        '`theme.colors` is the legacy color palette. Use a semantic token from `theme.tokens` instead.',
    },
  },
  create(context) {
    if (context.filename.includes(THEME_DIR)) {
      return {};
    }

    return {
      MemberExpression(node) {
        if (isNamed(node, 'colors') && isTheme(node.object)) {
          context.report({node, messageId: 'forbidden'});
        }
      },
    };
  },
});
