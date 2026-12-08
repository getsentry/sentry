/* eslint-disable import/no-nodejs-modules -- Linter rules run in Node.js. */
import {readFileSync} from 'node:fs';
import path from 'node:path';
/* eslint-enable import/no-nodejs-modules */

import {defineRule, type ESTree} from '@oxlint/plugins';

interface Options {
  /** Import prefixes and the directories they stand for, such as `{sentry: 'static/app'}`. */
  aliases?: Record<string, string>;
  /** Files whose `import('…')` calls load routes. Those modules keep their default export. */
  routeFiles?: string[];
}

const importCallPattern = /\bimport\s*\(\s*(['"])([^'"]+)\1/gu;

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
  return routeFiles.some(routeFile => {
    const routePath = path.resolve(cwd, routeFile);
    for (const match of readFile(routePath).matchAll(importCallPattern)) {
      const specifier = match[2]!;
      const [prefix = '', ...rest] = specifier.split('/');
      const target = specifier.startsWith('.')
        ? path.resolve(path.dirname(routePath), specifier)
        : Object.hasOwn(aliases, prefix)
          ? path.resolve(cwd, aliases[prefix]!, ...rest)
          : undefined;
      if (target !== undefined && toModulePath(target) === modulePath) {
        return true;
      }
    }
    return false;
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

    function visitDeclaration(
      exported: ESTree.Node,
      declaration: ESTree.ExportDefaultDeclaration
    ) {
      switch (exported.type) {
        case 'ClassDeclaration':
        case 'FunctionDeclaration': {
          context.report({
            node: declaration,
            messageId: 'forbidden',
            fix: exported.id
              ? fixer => [
                  fixer.replaceTextRange(
                    [declaration.range[0], exported.range[0]],
                    'export '
                  ),
                ]
              : undefined,
          });
          return;
        }

        case 'Identifier': {
          const declarationToExport = findTopLevelDeclaration(
            context.sourceCode.ast.body,
            exported.name
          );

          context.report({
            node: declaration,
            messageId: 'forbidden',
            fix: declarationToExport
              ? fixer => {
                  const text = context.sourceCode.getText();
                  let removeStart = declaration.range[0];
                  while (removeStart > 0 && ' \t'.includes(text[removeStart - 1]!)) {
                    removeStart--;
                  }
                  if (removeStart > 0 && text[removeStart - 1] === '\n') {
                    removeStart--;
                  }
                  return [
                    fixer.insertTextBefore(declarationToExport, 'export '),
                    fixer.removeRange([removeStart, declaration.range[1]]),
                  ];
                }
              : undefined,
          });
          return;
        }

        case 'TSAsExpression':
          visitDeclaration(exported.expression, declaration);
          return;

        default:
          context.report({node: declaration, messageId: 'forbidden'});
      }
    }

    let exempt: boolean | undefined;
    function isExempt() {
      exempt ??= isRouteModule(context.filename, context.cwd, options);
      return exempt;
    }

    function reportExportedDefault(
      node: ESTree.ExportAllDeclaration | ESTree.ExportSpecifier,
      exported: ESTree.ModuleExportName | null
    ) {
      const exportedName = exported?.type === 'Literal' ? exported.value : exported?.name;
      if (exportedName === 'default' && !isExempt()) {
        context.report({node, messageId: 'forbidden'});
      }
    }

    return {
      ExportAllDeclaration(node) {
        reportExportedDefault(node, node.exported);
      },
      ExportDefaultDeclaration(node) {
        if (!isExempt()) {
          visitDeclaration(node.declaration, node);
        }
      },
      ExportSpecifier(node) {
        reportExportedDefault(node, node.exported);
      },
    };
  },
});
