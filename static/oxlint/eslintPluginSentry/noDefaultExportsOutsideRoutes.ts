/* eslint-disable import/no-nodejs-modules -- Linter rules run in Node.js. */
import {readFileSync} from 'node:fs';
import path from 'node:path';
/* eslint-enable import/no-nodejs-modules */

import {defineRule, type ESTree, type FixFn} from '@oxlint/plugins';

interface Options {
  /**
   * Import prefixes and the directories they stand for, such as
   * `{sentry: 'static/app'}`.
   */
  aliases?: Record<string, string>;
  /**
   * Files whose `import('…')` calls load routes. Those modules keep their
   * default export.
   */
  routeFiles?: string[];
}

// Matches the specifier in `import('sentry/views/foo')`.
const importCallPattern = /(?<=\bimport\s*\(\s*['"])[^'"]+/gu;

// `views/foo/index.tsx`, `views/foo.tsx` and `views/foo` name the same module.
function toModulePath(fileName: string): string {
  return fileName.replace(/\.[cm]?[jt]sx?$/u, '').replace(/[/\\]index$/u, '');
}

function readFile(fileName: string): string {
  try {
    return readFileSync(fileName, 'utf8');
  } catch {
    return '';
  }
}

function resolveSpecifier(
  specifier: string,
  routePath: string,
  cwd: string,
  aliases: Map<string, string>
): string | undefined {
  if (specifier.startsWith('.')) {
    return path.resolve(path.dirname(routePath), specifier);
  }
  const [prefix = '', ...rest] = specifier.split('/');
  const aliasPath = aliases.get(prefix);
  if (aliasPath === undefined) {
    return undefined;
  }
  return path.resolve(cwd, aliasPath, ...rest);
}

/**
 * Whether a route file lazy-loads this file. Route files are read on each call,
 * so an edit to one applies to the next file linted, also in the LSP.
 */
function isRouteModule(
  fileName: string,
  cwd: string,
  {aliases = {}, routeFiles = []}: Options
): boolean {
  const modulePath = toModulePath(path.resolve(cwd, fileName));
  const aliasPaths = new Map(Object.entries(aliases));
  return routeFiles.some(routeFile => {
    const routePath = path.resolve(cwd, routeFile);
    return readFile(routePath)
      .matchAll(importCallPattern)
      .some(([specifier]) => {
        const target = resolveSpecifier(specifier, routePath, cwd, aliasPaths);
        return target !== undefined && toModulePath(target) === modulePath;
      });
  });
}

function findTopLevelDeclaration(body: ESTree.Program['body'], name: string) {
  return body.find(statement => {
    switch (statement.type) {
      case 'FunctionDeclaration':
      case 'ClassDeclaration':
      case 'TSEnumDeclaration':
      case 'TSInterfaceDeclaration':
      case 'TSTypeAliasDeclaration':
        return statement.id?.name === name;
      case 'VariableDeclaration':
        return statement.declarations.some(
          declaration =>
            declaration.id.type === 'Identifier' && declaration.id.name === name
        );
      default:
        return false;
    }
  });
}

// Back up over the statement's indentation and the newline before it, so removing
// the statement removes its whole line.
function lineStart(text: string, start: number): number {
  return text.slice(0, start).search(/\n?[ \t]*$/u);
}

export const noDefaultExportsOutsideRoutes = defineRule({
  meta: {
    type: 'problem',
    docs: {description: 'Disallow default exports outside modules that routes lazy-load'},
    fixable: 'code',
    schema: [
      {
        type: 'object',
        properties: {
          aliases: {type: 'object', additionalProperties: {type: 'string'}},
          routeFiles: {type: 'array', items: {type: 'string'}},
        },
        additionalProperties: false,
      },
    ],
    messages: {
      forbidden:
        'We prefer named exports. Default exports are only allowed in modules that routes lazy-load. For a new route file, add it to `routeFiles` in oxlint.config.ts.',
    },
  },

  create(context) {
    const options = (context.options[0] ?? {}) as Options;
    let exempt: boolean | undefined;
    const isExempt = () =>
      (exempt ??= isRouteModule(context.filename, context.cwd, options));

    function getFix(
      exported: ESTree.Node,
      declaration: ESTree.ExportDefaultDeclaration
    ): FixFn | undefined {
      switch (exported.type) {
        // `export default x as T` fixes the same way as `export default x`.
        case 'TSAsExpression':
          return getFix(exported.expression, declaration);

        // `export default function foo() {}` becomes `export function foo() {}`.
        case 'ClassDeclaration':
        case 'FunctionDeclaration':
          if (!exported.id) {
            return undefined;
          }
          return fixer =>
            fixer.replaceTextRange([declaration.range[0], exported.range[0]], 'export ');

        // `function foo() {}` + `export default foo` becomes `export function foo() {}`.
        case 'Identifier': {
          const target = findTopLevelDeclaration(
            context.sourceCode.ast.body,
            exported.name
          );
          if (!target) {
            return undefined;
          }
          const start = lineStart(context.sourceCode.getText(), declaration.range[0]);
          return fixer => [
            fixer.insertTextBefore(target, 'export '),
            fixer.removeRange([start, declaration.range[1]]),
          ];
        }

        default:
          return undefined;
      }
    }

    function reportExportedDefault(
      node: ESTree.ExportAllDeclaration | ESTree.ExportSpecifier,
      exported: ESTree.ModuleExportName | null
    ) {
      const name = exported?.type === 'Literal' ? exported.value : exported?.name;
      if (name === 'default' && !isExempt()) {
        context.report({node, messageId: 'forbidden'});
      }
    }

    return {
      ExportAllDeclaration(node) {
        reportExportedDefault(node, node.exported);
      },
      ExportDefaultDeclaration(node) {
        if (!isExempt()) {
          context.report({
            node,
            messageId: 'forbidden',
            fix: getFix(node.declaration, node),
          });
        }
      },
      ExportSpecifier(node) {
        reportExportedDefault(node, node.exported);
      },
    };
  },
});
