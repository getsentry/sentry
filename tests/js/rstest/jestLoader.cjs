const {Buffer} = require('node:buffer');
const {parseSync} = require('@swc/core');

// Rstest transforms module mocks only when called directly on rs. Keep
// Jest's types, strings, comments and all other property accesses intact.
const moduleApis = new Set([
  'mock',
  'unmock',
  'doMock',
  'dontMock',
  'requireActual',
  'requireMock',
  'resetModules',
]);
const moduleApiPattern = new RegExp(`\\b(?:${[...moduleApis].join('|')})\\b`);
/**
 * @this {{resourcePath:string}}
 * @param {string} source
 */
module.exports = function jestLoader(source) {
  // Skip the extra SWC parse for files that only use spies, timers or jest.fn().
  if (!source.includes('jest') || !moduleApiPattern.test(source)) {
    return source;
  }
  const ast = parseSync(source, {
    syntax: 'typescript',
    tsx: this.resourcePath.endsWith('x'),
  });
  // SWC spans are one-based byte offsets. Preserve source positions.
  const bytes = Buffer.from(source);
  /** @param {unknown} node */
  function visit(node) {
    if (!node || typeof node !== 'object') {
      return;
    }
    if ('type' in node && node.type === 'CallExpression') {
      const {callee} = /** @type {import('@swc/core').CallExpression} */ (node);
      if (callee.type === 'MemberExpression') {
        const {object, property} = callee;
        if (
          object.type === 'Identifier' &&
          object.value === 'jest' &&
          property.type === 'Identifier' &&
          moduleApis.has(property.value)
        ) {
          bytes.write('rs  ', object.span.start - 1);
        }
      }
    }
    for (const child of Object.values(node)) {
      visit(child);
    }
  }
  visit(ast);
  return bytes.toString();
};
