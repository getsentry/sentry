import {defineRule, type ESTree} from '@oxlint/plugins';

// ESLint rule: no-legacy-colors
//
// Disallows the legacy `theme.colors` palette outside the Scraps theme. Its
// colors are raw palette steps, so they don't say what an element is for and
// don't follow the semantic tokens in `theme.tokens`.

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
      return keyName(node.property, node.computed) === 'theme';
    case 'CallExpression':
      return node.callee.type === 'Identifier' && THEME_FACTORIES.has(node.callee.name);
    default:
      return false;
  }
}

function keyName(key: ESTree.Node, computed: boolean): string | undefined {
  if (key.type === 'Literal') {
    return typeof key.value === 'string' ? key.value : undefined;
  }
  return !computed && key.type === 'Identifier' ? key.name : undefined;
}

/**
 * Whether `pattern` destructures a theme, as in `const {colors} = useTheme()`
 * or `({theme: {colors}}) => ...`.
 */
function destructuresTheme(pattern: ESTree.ObjectPattern): boolean {
  const {parent} = pattern;
  if (parent.type === 'VariableDeclarator') {
    return parent.id === pattern && parent.init !== null && isTheme(parent.init);
  }
  if (parent.type === 'Property' && parent.value === pattern) {
    const name = keyName(parent.key, parent.computed);
    return name === 'theme' || name?.endsWith('Theme') === true;
  }
  return false;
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
        if (keyName(node.property, node.computed) === 'colors' && isTheme(node.object)) {
          context.report({node, messageId: 'forbidden'});
        }
      },
      ObjectPattern(node) {
        if (!destructuresTheme(node)) {
          return;
        }
        for (const property of node.properties) {
          if (
            property.type === 'Property' &&
            keyName(property.key, property.computed) === 'colors'
          ) {
            context.report({node: property, messageId: 'forbidden'});
          }
        }
      },
    };
  },
});
