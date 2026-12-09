/* eslint-disable import/no-nodejs-modules -- Linter rules run in Node.js. */
import {existsSync, statSync} from 'node:fs';
import path from 'node:path';
/* eslint-enable import/no-nodejs-modules */

import {
  type Range,
  defineRule,
  type ESTree,
  type Fix,
  type Fixer,
  type Scope,
  type Variable,
} from '@oxlint/plugins';
import {
  type ArrowFunction,
  type BindingName,
  type Expression,
  type FunctionDeclaration,
  type FunctionExpression,
  isArrowFunction,
  isAsExpression,
  isBigIntLiteral,
  isExportAssignment,
  isExportDeclaration,
  isFunctionDeclaration,
  isFunctionExpression,
  isIdentifier,
  isImportDeclaration,
  isNamedExports,
  isNamedImports,
  isNonNullExpression,
  isNumericLiteral,
  isObjectBindingPattern,
  isParenthesizedExpression,
  isPrefixUnaryExpression,
  isSatisfiesExpression,
  isStringLiteralLikeNode,
  isTypeAssertion,
  isVariableStatement,
  ModifierFlags,
  type NodeArray,
  type ObjectBindingPattern,
  type PropertyName,
  ScriptKind,
  type SourceFile,
  SyntaxKind,
  type VariableDeclaration,
} from 'tsrs/ast';
import {API, type ModuleResolver} from 'tsrs/sync';

const NOT_HARDCODED = Symbol('not hardcoded');

type HardcodedValue = string | number | boolean | bigint | null;

interface DefaultValue {
  name: string;
  value: HardcodedValue;
}

interface FunctionDefaults {
  objectProperties: Map<number, Map<string, DefaultValue>>;
  positional: Map<number, DefaultValue>;
}

function getHardcodedValue(node: ESTree.Node): HardcodedValue | typeof NOT_HARDCODED {
  if (
    node.type === 'TSAsExpression' ||
    node.type === 'TSSatisfiesExpression' ||
    node.type === 'TSTypeAssertion' ||
    node.type === 'TSNonNullExpression'
  ) {
    return getHardcodedValue(node.expression);
  }

  if (node.type === 'Literal') {
    if (
      node.value === null ||
      typeof node.value === 'string' ||
      typeof node.value === 'number' ||
      typeof node.value === 'boolean' ||
      typeof node.value === 'bigint'
    ) {
      return node.value;
    }
    return NOT_HARDCODED;
  }

  if (node.type === 'TemplateLiteral' && node.expressions.length === 0) {
    return node.quasis[0]?.value.cooked ?? NOT_HARDCODED;
  }

  if (node.type === 'UnaryExpression' && node.argument.type === 'Literal') {
    const operand = node.argument.value;
    if (typeof operand === 'number' && node.operator === '+') {
      return operand;
    }
    if (
      (typeof operand === 'number' || typeof operand === 'bigint') &&
      node.operator === '-'
    ) {
      return -operand;
    }
  }

  return NOT_HARDCODED;
}

function getPropertyName(key: ESTree.PropertyKey, computed: boolean): string | undefined {
  if (computed) {
    return undefined;
  }
  if (key.type === 'Identifier') {
    return key.name;
  }
  if (
    key.type === 'Literal' &&
    (typeof key.value === 'string' || typeof key.value === 'number')
  ) {
    return String(key.value);
  }
  return undefined;
}

function getObjectDefaults(pattern: ESTree.ObjectPattern) {
  const defaults = new Map<string, DefaultValue>();

  for (const property of pattern.properties) {
    if (property.type !== 'Property' || property.value.type !== 'AssignmentPattern') {
      continue;
    }

    const name = getPropertyName(property.key, property.computed);
    const value = getHardcodedValue(property.value.right);
    if (name !== undefined && value !== NOT_HARDCODED) {
      defaults.set(name, {name, value});
    }
  }

  return defaults;
}

function getFunctionDefaults(
  node: ESTree.ArrowFunctionExpression | ESTree.Function
): FunctionDefaults {
  const defaults: FunctionDefaults = {objectProperties: new Map(), positional: new Map()};

  const runtimeParameters = node.params.filter(
    parameter => parameter.type !== 'Identifier' || parameter.name !== 'this'
  );
  runtimeParameters.forEach((parameter, index) => {
    if (parameter.type === 'AssignmentPattern') {
      if (parameter.left.type === 'Identifier') {
        const value = getHardcodedValue(parameter.right);
        if (value !== NOT_HARDCODED) {
          defaults.positional.set(index, {name: parameter.left.name, value});
        }
      } else if (parameter.left.type === 'ObjectPattern') {
        const properties = getObjectDefaults(parameter.left);
        if (properties.size > 0) {
          defaults.objectProperties.set(index, properties);
        }
      }
      return;
    }

    if (parameter.type === 'ObjectPattern') {
      const properties = getObjectDefaults(parameter);
      if (properties.size > 0) {
        defaults.objectProperties.set(index, properties);
      }
    }
  });

  return defaults;
}

function hasDefaults(defaults: FunctionDefaults): boolean {
  return defaults.positional.size > 0 || defaults.objectProperties.size > 0;
}

type TypeScriptFunction = ArrowFunction | FunctionDeclaration | FunctionExpression;

function unwrapTypeScriptExpression(node: Expression): Expression {
  if (
    isAsExpression(node) ||
    isTypeAssertion(node) ||
    isNonNullExpression(node) ||
    isParenthesizedExpression(node) ||
    isSatisfiesExpression(node)
  ) {
    return unwrapTypeScriptExpression(node.expression);
  }
  return node;
}

function getTypeScriptHardcodedValue(
  expression: Expression
): HardcodedValue | typeof NOT_HARDCODED {
  const node = unwrapTypeScriptExpression(expression);

  if (isStringLiteralLikeNode(node)) {
    return node.text;
  }
  if (isNumericLiteral(node)) {
    return Number(node.text);
  }
  if (isBigIntLiteral(node)) {
    return BigInt(node.text.slice(0, -1));
  }
  if (node.kind === SyntaxKind.TrueKeyword) {
    return true;
  }
  if (node.kind === SyntaxKind.FalseKeyword) {
    return false;
  }
  if (node.kind === SyntaxKind.NullKeyword) {
    return null;
  }
  if (isPrefixUnaryExpression(node)) {
    const operand = getTypeScriptHardcodedValue(node.operand);
    if (typeof operand === 'number') {
      if (node.operator === SyntaxKind.MinusToken) {
        return -operand;
      }
      if (node.operator === SyntaxKind.PlusToken) {
        return operand;
      }
    }
    if (typeof operand === 'bigint' && node.operator === SyntaxKind.MinusToken) {
      return -operand;
    }
  }
  return NOT_HARDCODED;
}

function getTypeScriptPropertyName(node: BindingName | PropertyName): string | undefined {
  if (isIdentifier(node) || isStringLiteralLikeNode(node)) {
    return node.text;
  }
  if (isNumericLiteral(node)) {
    return String(Number(node.text));
  }
  return undefined;
}

function getTypeScriptObjectDefaults(pattern: ObjectBindingPattern) {
  const defaults = new Map<string, DefaultValue>();

  for (const element of pattern.elements) {
    const key = element.propertyName ?? element.name;
    if (!element.initializer || !key) {
      continue;
    }

    const name = getTypeScriptPropertyName(key);
    const value = getTypeScriptHardcodedValue(element.initializer);
    if (name !== undefined && value !== NOT_HARDCODED) {
      defaults.set(name, {name, value});
    }
  }

  return defaults;
}

function getTypeScriptFunctionDefaults(node: TypeScriptFunction): FunctionDefaults {
  const defaults: FunctionDefaults = {objectProperties: new Map(), positional: new Map()};
  let runtimeIndex = 0;

  for (const parameter of node.parameters) {
    if (isIdentifier(parameter.name) && parameter.name.text === 'this') {
      continue;
    }

    if (parameter.initializer && isIdentifier(parameter.name)) {
      const value = getTypeScriptHardcodedValue(parameter.initializer);
      if (value !== NOT_HARDCODED) {
        defaults.positional.set(runtimeIndex, {name: parameter.name.text, value});
      }
    } else if (isObjectBindingPattern(parameter.name)) {
      const properties = getTypeScriptObjectDefaults(parameter.name);
      if (properties.size > 0) {
        defaults.objectProperties.set(runtimeIndex, properties);
      }
    }

    runtimeIndex++;
  }

  return defaults;
}

function getFunctionLikeDeclaration(
  declaration: VariableDeclaration
): TypeScriptFunction | undefined {
  if (!declaration.initializer) {
    return undefined;
  }

  const initializer = unwrapTypeScriptExpression(declaration.initializer);
  return isFunctionExpression(initializer) || isArrowFunction(initializer)
    ? initializer
    : undefined;
}

interface SyntacticResolver {
  defaultsByExport: Map<string, FunctionDefaults | null>;
  moduleResolver: ModuleResolver;
  // Each tsrs resolution is a round trip to its process, so keep the answers.
  resolvedModules: Map<string, string | undefined>;
  sourceFiles: Map<string, CachedSourceFile>;
}

interface CachedSourceFile {
  modifiedTime: number | undefined;
  sourceFile: SourceFile | null;
}

// `new API()` spawns the tsrs process, and oxlint loads every rule in the
// plugin, so wait until an import actually needs resolving.
let api: API | undefined;
let debugErrorReported = false;
const configPathByDirectory = new Map<string, string | null>();
const resolverByConfig = new Map<string, SyntacticResolver | null>();
const packageScopeByDirectory = new Map<string, string>();
// Oxlint keeps JS plugin modules alive in the LSP. Index cached source files so
// relinting an edited dependency can refresh its AST without rebuilding a Program.
const resolversBySourceFile = new Map<string, Set<SyntacticResolver>>();

function findConfigFile(directory: string): string | null {
  for (let current = directory; ; current = path.dirname(current)) {
    const configPath = path.join(current, 'tsconfig.json');
    if (existsSync(configPath)) {
      return configPath;
    }
    if (path.dirname(current) === current) {
      return null;
    }
  }
}

function getConfigPath(fileName: string): string | undefined {
  const directory = path.dirname(fileName);
  if (!configPathByDirectory.has(directory)) {
    configPathByDirectory.set(directory, findConfigFile(directory));
  }
  return configPathByDirectory.get(directory) ?? undefined;
}

function getApi(): API {
  api ??= new API({cwd: process.cwd()});
  return api;
}

function createSyntacticResolver(configPath: string): SyntacticResolver | undefined {
  const {config} = getApi().readConfigFile(configPath);
  if (!config) {
    return undefined;
  }

  // Module resolution only needs the inherited compiler options. Drop `files`
  // and `include` so each new lint process doesn't enumerate every project file.
  const {options} = getApi().parseJsonConfigFileContent(
    {...config, files: [], include: []},
    {configFileName: configPath}
  );
  return {
    defaultsByExport: new Map(),
    moduleResolver: getApi().createModuleResolver(options),
    resolvedModules: new Map(),
    sourceFiles: new Map(),
  };
}

function getSyntacticResolver(fileName: string): SyntacticResolver | undefined {
  const configPath = getConfigPath(fileName);
  if (!configPath) {
    return undefined;
  }
  if (!resolverByConfig.has(configPath)) {
    resolverByConfig.set(configPath, createSyntacticResolver(configPath) ?? null);
  }
  return resolverByConfig.get(configPath) ?? undefined;
}

function getScriptKind(fileName: string): ScriptKind {
  return fileName.endsWith('x') ? ScriptKind.TSX : ScriptKind.TS;
}

function getModifiedTime(fileName: string): number | undefined {
  return statSync(fileName, {throwIfNoEntry: false})?.mtimeMs;
}

// Only the local AST is read, so each remote copy is released right away.
function parseSourceFile(fileName: string, source: string): SourceFile {
  using retained = getApi().createSourceFile(fileName, source, {
    scriptKind: getScriptKind(fileName),
  });
  return retained.sourceFile;
}

function readSourceFile(fileName: string): SourceFile {
  using retained = getApi().createSourceFileFromFile(fileName, {
    scriptKind: getScriptKind(fileName),
  });
  return retained.sourceFile;
}

function updateCachedSourceFile(fileName: string, source: string): void {
  const resolvers = resolversBySourceFile.get(fileName);
  if (!resolvers) {
    return;
  }

  const staleResolvers = [...resolvers].filter(
    resolver => resolver.sourceFiles.get(fileName)?.sourceFile?.text !== source
  );
  if (staleResolvers.length === 0) {
    return;
  }

  const sourceFile = parseSourceFile(fileName, source);
  const modifiedTime = getModifiedTime(fileName);
  for (const resolver of staleResolvers) {
    resolver.sourceFiles.set(fileName, {modifiedTime, sourceFile});
    // Resolved defaults may come from this file, directly or via re-exports.
    resolver.defaultsByExport.clear();
  }
}

function getSourceFile(
  resolver: SyntacticResolver,
  fileName: string
): SourceFile | undefined {
  const modifiedTime = getModifiedTime(fileName);
  const cached = resolver.sourceFiles.get(fileName);
  if (cached && modifiedTime !== undefined && cached.modifiedTime === modifiedTime) {
    return cached.sourceFile ?? undefined;
  }

  const sourceFile = modifiedTime === undefined ? undefined : readSourceFile(fileName);
  resolver.sourceFiles.set(fileName, {modifiedTime, sourceFile: sourceFile ?? null});
  resolversBySourceFile.getOrInsertComputed(fileName, () => new Set()).add(resolver);
  return sourceFile;
}

function hasModifier(node: {modifierFlags: ModifierFlags}, flag: ModifierFlags): boolean {
  return (node.modifierFlags & flag) !== 0;
}

function getVariableDefaults(
  declarations: NodeArray<VariableDeclaration>,
  name: string
): FunctionDefaults | undefined {
  for (const declaration of declarations) {
    if (!isIdentifier(declaration.name) || declaration.name.text !== name) {
      continue;
    }
    const functionDeclaration = getFunctionLikeDeclaration(declaration);
    if (functionDeclaration) {
      const defaults = getTypeScriptFunctionDefaults(functionDeclaration);
      if (hasDefaults(defaults)) {
        return defaults;
      }
    }
  }
  return undefined;
}

// Bare specifiers only depend on tsconfig `paths`, package.json files and
// node_modules folders, so they resolve the same from every directory below the
// nearest one that has either.
function getPackageScope(directory: string): string {
  return packageScopeByDirectory.getOrInsertComputed(directory, () => {
    const parent = path.dirname(directory);
    return parent === directory ||
      existsSync(path.join(directory, 'package.json')) ||
      existsSync(path.join(directory, 'node_modules'))
      ? directory
      : getPackageScope(parent);
  });
}

function resolveModule(
  resolver: SyntacticResolver,
  containingFile: string,
  moduleSpecifier: string
): string | undefined {
  const directory = path.dirname(containingFile);
  const scope =
    moduleSpecifier.startsWith('.') || path.isAbsolute(moduleSpecifier)
      ? directory
      : getPackageScope(directory);
  return resolver.resolvedModules.getOrInsertComputed(
    `${scope}\0${moduleSpecifier}`,
    () =>
      resolver.moduleResolver.resolveModuleName(moduleSpecifier, directory).resolvedModule
        ?.resolvedFileName
  );
}

function resolveModuleExport(
  resolver: SyntacticResolver,
  containingFile: string,
  moduleSpecifier: string,
  exportName: string,
  seen: Set<string>
): FunctionDefaults | undefined {
  const resolvedFileName = resolveModule(resolver, containingFile, moduleSpecifier);
  return resolvedFileName
    ? resolveExportedDefaults(resolver, resolvedFileName, exportName, seen)
    : undefined;
}

function resolveLocalDefaults(
  resolver: SyntacticResolver,
  sourceFile: SourceFile,
  name: string,
  seen: Set<string>
): FunctionDefaults | undefined {
  for (const statement of sourceFile.statements) {
    if (isFunctionDeclaration(statement) && statement.name?.text === name) {
      const defaults = getTypeScriptFunctionDefaults(statement);
      if (hasDefaults(defaults)) {
        return defaults;
      }
    }

    if (isVariableStatement(statement)) {
      const defaults = getVariableDefaults(statement.declarationList.declarations, name);
      if (defaults) {
        return defaults;
      }
    }

    if (
      isImportDeclaration(statement) &&
      isStringLiteralLikeNode(statement.moduleSpecifier)
    ) {
      const importClause = statement.importClause;
      if (importClause?.name?.text === name) {
        return resolveModuleExport(
          resolver,
          sourceFile.fileName,
          statement.moduleSpecifier.text,
          'default',
          seen
        );
      }

      const imports = importClause?.namedBindings;
      if (imports && isNamedImports(imports)) {
        const imported = imports.elements.find(element => element.name.text === name);
        if (imported) {
          return resolveModuleExport(
            resolver,
            sourceFile.fileName,
            statement.moduleSpecifier.text,
            (imported.propertyName ?? imported.name).text,
            seen
          );
        }
      }
    }
  }
  return undefined;
}

function resolveExportedDefaults(
  resolver: SyntacticResolver,
  fileName: string,
  exportName: string,
  seen: Set<string>
): FunctionDefaults | undefined {
  const resolvedFileName = path.resolve(fileName);
  const cacheKey = `${resolvedFileName}\0${exportName}`;
  if (resolver.defaultsByExport.has(cacheKey)) {
    return resolver.defaultsByExport.get(cacheKey) ?? undefined;
  }
  if (seen.has(cacheKey)) {
    return undefined;
  }
  seen.add(cacheKey);

  const sourceFile = getSourceFile(resolver, resolvedFileName);
  if (!sourceFile) {
    seen.delete(cacheKey);
    resolver.defaultsByExport.set(cacheKey, null);
    return undefined;
  }

  let defaults: FunctionDefaults | undefined;
  if (exportName === 'default') {
    for (const statement of sourceFile.statements) {
      if (
        isFunctionDeclaration(statement) &&
        hasModifier(statement, ModifierFlags.Default)
      ) {
        const candidate = getTypeScriptFunctionDefaults(statement);
        if (hasDefaults(candidate)) {
          defaults = candidate;
          break;
        }
      }
      if (isExportAssignment(statement) && !statement.isExportEquals) {
        const expression = unwrapTypeScriptExpression(statement.expression);
        if (isFunctionExpression(expression) || isArrowFunction(expression)) {
          const candidate = getTypeScriptFunctionDefaults(expression);
          if (hasDefaults(candidate)) {
            defaults = candidate;
            break;
          }
        } else if (isIdentifier(expression)) {
          defaults = resolveLocalDefaults(resolver, sourceFile, expression.text, seen);
          if (defaults) {
            break;
          }
        }
      }
    }
  } else {
    for (const statement of sourceFile.statements) {
      if (
        isFunctionDeclaration(statement) &&
        statement.name?.text === exportName &&
        hasModifier(statement, ModifierFlags.Export)
      ) {
        const candidate = getTypeScriptFunctionDefaults(statement);
        if (hasDefaults(candidate)) {
          defaults = candidate;
          break;
        }
      }
      if (
        isVariableStatement(statement) &&
        hasModifier(statement, ModifierFlags.Export)
      ) {
        defaults = getVariableDefaults(
          statement.declarationList.declarations,
          exportName
        );
        if (defaults) {
          break;
        }
      }
    }
  }

  if (!defaults) {
    for (const statement of sourceFile.statements) {
      if (!isExportDeclaration(statement)) {
        continue;
      }

      const moduleSpecifier =
        statement.moduleSpecifier && isStringLiteralLikeNode(statement.moduleSpecifier)
          ? statement.moduleSpecifier.text
          : undefined;
      if (statement.exportClause && isNamedExports(statement.exportClause)) {
        const exported = statement.exportClause.elements.find(
          element => element.name.text === exportName
        );
        if (!exported) {
          continue;
        }
        const localName = (exported.propertyName ?? exported.name).text;
        defaults = moduleSpecifier
          ? resolveModuleExport(
              resolver,
              sourceFile.fileName,
              moduleSpecifier,
              localName,
              seen
            )
          : resolveLocalDefaults(resolver, sourceFile, localName, seen);
      } else if (!statement.exportClause && moduleSpecifier && exportName !== 'default') {
        defaults = resolveModuleExport(
          resolver,
          sourceFile.fileName,
          moduleSpecifier,
          exportName,
          seen
        );
      }

      if (defaults) {
        break;
      }
    }
  }

  seen.delete(cacheKey);
  resolver.defaultsByExport.set(cacheKey, defaults ?? null);
  return defaults;
}

function getImportedBinding(
  variable: Variable
): {exportName: string; moduleSpecifier: string} | undefined {
  const definition = variable.defs.find(candidate => candidate.type === 'ImportBinding');
  if (
    definition?.parent?.type !== 'ImportDeclaration' ||
    typeof definition.parent.source.value !== 'string'
  ) {
    return undefined;
  }

  switch (definition.node.type) {
    case 'ImportDefaultSpecifier':
      return {exportName: 'default', moduleSpecifier: definition.parent.source.value};
    case 'ImportSpecifier':
      return {
        exportName:
          definition.node.imported.type === 'Identifier'
            ? definition.node.imported.name
            : String(definition.node.imported.value),
        moduleSpecifier: definition.parent.source.value,
      };
    default:
      return undefined;
  }
}

function objectExpressionHasHardcodedCandidate(node: ESTree.ObjectExpression): boolean {
  if (node.properties.some(property => property.type === 'SpreadElement')) {
    return false;
  }

  return node.properties.some(
    property =>
      property.type === 'Property' &&
      getPropertyName(property.key, property.computed) !== undefined &&
      getHardcodedValue(property.value) !== NOT_HARDCODED
  );
}

function callHasHardcodedCandidate(node: ESTree.CallExpression): boolean {
  const spreadIndex = node.arguments.findIndex(
    argument => argument.type === 'SpreadElement'
  );
  const alignedArgumentCount = spreadIndex === -1 ? node.arguments.length : spreadIndex;

  if (spreadIndex === -1) {
    const lastArgument = node.arguments.at(-1);
    if (lastArgument && getHardcodedValue(lastArgument) !== NOT_HARDCODED) {
      return true;
    }
  }

  return node.arguments
    .slice(0, alignedArgumentCount)
    .some(
      argument =>
        argument.type === 'ObjectExpression' &&
        objectExpressionHasHardcodedCandidate(argument)
    );
}

function getJSXAttributeValue(
  attribute: ESTree.JSXAttribute
): HardcodedValue | typeof NOT_HARDCODED {
  if (!attribute.value) {
    return true;
  }
  if (attribute.value.type === 'JSXExpressionContainer') {
    return getHardcodedValue(attribute.value.expression);
  }
  return getHardcodedValue(attribute.value);
}

function elementHasHardcodedCandidate(node: ESTree.JSXOpeningElement): boolean {
  if (node.attributes.some(attribute => attribute.type === 'JSXSpreadAttribute')) {
    return false;
  }

  return node.attributes.some(
    attribute =>
      attribute.type === 'JSXAttribute' &&
      attribute.name.type === 'JSXIdentifier' &&
      getJSXAttributeValue(attribute) !== NOT_HARDCODED
  );
}

function formatHardcodedValue(value: HardcodedValue): string {
  if (typeof value === 'string') {
    return JSON.stringify(value);
  }
  if (typeof value === 'bigint') {
    return `${value}n`;
  }
  if (typeof value === 'number' && Object.is(value, -0)) {
    return '-0';
  }
  return String(value);
}

export const noRedundantDefaultArgument = defineRule({
  meta: {
    type: 'suggestion',
    docs: {
      description:
        'Disallow hardcoded function arguments and JSX props that equal their local default value.',
    },
    fixable: 'code',
    schema: [],
    messages: {
      redundantDefaultValue:
        'Do not pass the default value ({{value}}) for "{{name}}". Omit this {{kind}}.',
    },
  },
  create(context) {
    const currentFileName = path.resolve(context.filename);
    updateCachedSourceFile(currentFileName, context.sourceCode.text);
    const defaultsByVariable = new Map<Variable, FunctionDefaults>();
    const importedDefaultsByVariable = new Map<Variable, FunctionDefaults | null>();
    const stableByVariable = new WeakMap<Variable, boolean>();
    let syntacticResolver: SyntacticResolver | null | undefined;
    const calls: Array<{node: ESTree.CallExpression; variable: Variable}> = [];
    const elements: Array<{node: ESTree.JSXOpeningElement; variable: Variable}> = [];

    function resolveVariable(
      node: ESTree.IdentifierReference | ESTree.BindingIdentifier | ESTree.JSXIdentifier
    ) {
      let scope: Scope | null = context.sourceCode.getScope(node);
      while (scope) {
        const variable = scope.set.get(node.name);
        if (variable) {
          return variable;
        }
        scope = scope.upper;
      }
      return;
    }

    function getImportedDefaults(variable: Variable) {
      if (importedDefaultsByVariable.has(variable)) {
        return importedDefaultsByVariable.get(variable);
      }

      const imported = getImportedBinding(variable);
      if (!imported) {
        importedDefaultsByVariable.set(variable, null);
        return;
      }

      // DEBUG: temporary, prints the first lookup error in CI. Remove before merge.
      let defaults: FunctionDefaults | undefined;
      try {
        if (syntacticResolver === undefined) {
          syntacticResolver = getSyntacticResolver(currentFileName) ?? null;
        }
        defaults = syntacticResolver
          ? resolveModuleExport(
              syntacticResolver,
              currentFileName,
              imported.moduleSpecifier,
              imported.exportName,
              new Set()
            )
          : undefined;
      } catch (error) {
        if (!debugErrorReported) {
          debugErrorReported = true;
          process.stderr.write(
            `\n[no-redundant-default-argument debug] ${currentFileName} importing ${imported.moduleSpecifier}\n` +
              `node ${process.version} ${process.platform}-${process.arch} execPath=${process.execPath}\n` +
              `getOrInsertComputed=${typeof Map.prototype.getOrInsertComputed} api=${api === undefined ? 'unset' : 'set'} cwd=${process.cwd()}\n` +
              `${error instanceof Error ? `${error.stack}\ncause: ${String(error.cause)}` : String(error)}\n\n`
          );
        }
        throw error;
      }
      importedDefaultsByVariable.set(variable, defaults ?? null);
      return defaults;
    }

    function getDefaults(variable: Variable) {
      return defaultsByVariable.get(variable) ?? getImportedDefaults(variable);
    }

    function registerFunction(
      identifier: ESTree.BindingIdentifier,
      node: ESTree.ArrowFunctionExpression | ESTree.Function
    ) {
      const defaults = getFunctionDefaults(node);
      if (!hasDefaults(defaults)) {
        return;
      }

      const variable = resolveVariable(identifier);
      if (variable) {
        defaultsByVariable.set(variable, defaults);
      }
    }

    function report(
      node: ESTree.Node,
      defaultValue: DefaultValue,
      kind: string,
      fix?: (fixer: Fixer) => Fix | Fix[] | null
    ) {
      context.report({
        node,
        messageId: 'redundantDefaultValue',
        data: {
          kind,
          name: defaultValue.name,
          value: formatHardcodedValue(defaultValue.value),
        },
        ...(fix ? {fix} : {}),
      });
    }

    function rangeContainsComment(range: Range) {
      return context.sourceCode
        .getAllComments()
        .some(comment => comment.range[0] >= range[0] && comment.range[1] <= range[1]);
    }

    function removeTrailingArguments(
      fixer: Fixer,
      node: ESTree.CallExpression,
      firstIndex: number
    ) {
      const {sourceCode} = context;
      const firstArgument = node.arguments[firstIndex];
      const closingParen = sourceCode.getLastToken(node);
      if (!firstArgument || !closingParen) {
        return null;
      }

      const lastToken = sourceCode.getTokenBefore(closingParen);
      const tokenBeforeArguments =
        firstIndex === 0
          ? sourceCode.getTokenAfter(node.typeArguments ?? node.callee, {
              filter: token => token.value === '(',
            })
          : sourceCode.getTokenBefore(firstArgument, {
              filter: token => token.value === ',',
            });
      if (!lastToken || !tokenBeforeArguments) {
        return null;
      }

      const range: Range = [
        firstIndex === 0 ? tokenBeforeArguments.range[1] : tokenBeforeArguments.range[0],
        lastToken.range[1],
      ];
      return rangeContainsComment(range) ? null : fixer.removeRange(range);
    }

    function getContiguousRuns(indices: number[]) {
      const runs: Array<{end: number; start: number}> = [];
      for (const index of indices) {
        const previous = runs.at(-1);
        if (previous?.end === index - 1) {
          previous.end = index;
        } else {
          runs.push({end: index, start: index});
        }
      }
      return runs;
    }

    function removeObjectProperties(
      fixer: Fixer,
      node: ESTree.ObjectExpression,
      indices: number[]
    ) {
      const ranges: Range[] = [];
      for (const {end, start} of getContiguousRuns(indices)) {
        const firstProperty = node.properties[start];
        const lastProperty = node.properties[end];
        if (!firstProperty || !lastProperty) {
          return null;
        }

        const nextProperty = node.properties[end + 1];
        if (nextProperty) {
          ranges.push([firstProperty.range[0], nextProperty.range[0]]);
          continue;
        }

        let rangeStart = firstProperty.range[0];
        if (start > 0) {
          const previousProperty = node.properties[start - 1];
          if (!previousProperty) {
            return null;
          }
          rangeStart = previousProperty.range[1];
        }

        const tokenAfter = context.sourceCode.getTokenAfter(lastProperty);
        ranges.push([
          rangeStart,
          tokenAfter?.value === ',' ? tokenAfter.range[1] : lastProperty.range[1],
        ]);
      }

      if (ranges.some(rangeContainsComment)) {
        return null;
      }
      return ranges.map(range => fixer.removeRange(range));
    }

    function removeJSXAttributes(
      fixer: Fixer,
      node: ESTree.JSXOpeningElement,
      indices: number[]
    ) {
      const ranges: Range[] = [];
      for (const {end, start} of getContiguousRuns(indices)) {
        const firstAttribute = node.attributes[start];
        const lastAttribute = node.attributes[end];
        if (!firstAttribute || !lastAttribute) {
          return null;
        }

        const nextAttribute = node.attributes[end + 1];
        if (nextAttribute) {
          ranges.push([firstAttribute.range[0], nextAttribute.range[0]]);
          continue;
        }

        let rangeStart = (node.typeArguments ?? node.name).range[1];
        if (start > 0) {
          const previousAttribute = node.attributes[start - 1];
          if (!previousAttribute) {
            return null;
          }
          rangeStart = previousAttribute.range[1];
        }
        ranges.push([rangeStart, lastAttribute.range[1]]);
      }

      if (ranges.some(rangeContainsComment)) {
        return null;
      }
      return ranges.map(range => fixer.removeRange(range));
    }

    function isStable(variable: Variable) {
      if (stableByVariable.has(variable)) {
        return stableByVariable.get(variable)!;
      }

      const stable = !variable.references.some(
        reference => reference.isWrite() && !reference.init
      );
      stableByVariable.set(variable, stable);
      return stable;
    }

    function checkObjectExpression(
      node: ESTree.ObjectExpression,
      defaults: Map<string, DefaultValue>
    ) {
      const seen = new Set<string>();
      const duplicates = new Set<string>();
      let redundantProperties: Array<{
        defaultValue: DefaultValue;
        index: number;
        name: string;
        property: ESTree.ObjectProperty | ESTree.ObjectMethodProperty;
      }> = [];

      for (let index = node.properties.length - 1; index >= 0; index--) {
        const property = node.properties[index];
        if (!property) {
          continue;
        }
        if (property.type === 'SpreadElement') {
          return;
        }
        if (property.type !== 'Property') {
          continue;
        }

        const name = getPropertyName(property.key, property.computed);
        if (name === undefined) {
          continue;
        }
        if (seen.has(name)) {
          duplicates.add(name);
          continue;
        }
        seen.add(name);

        const defaultValue = defaults.get(name);
        if (
          defaultValue &&
          Object.is(getHardcodedValue(property.value), defaultValue.value)
        ) {
          redundantProperties.push({defaultValue, index, name, property});
        }
      }

      redundantProperties = redundantProperties.filter(({name}) => !duplicates.has(name));
      redundantProperties.reverse();
      const indices = redundantProperties.map(({index}) => index);
      redundantProperties.forEach(({defaultValue, property}, index) => {
        report(
          property,
          defaultValue,
          'property',
          index === 0 ? fixer => removeObjectProperties(fixer, node, indices) : undefined
        );
      });
    }

    function checkCall(node: ESTree.CallExpression, defaults: FunctionDefaults) {
      const spreadIndex = node.arguments.findIndex(
        argument => argument.type === 'SpreadElement'
      );

      if (spreadIndex === -1) {
        let firstRedundantPosition = node.arguments.length;

        for (let index = node.arguments.length - 1; index >= 0; index--) {
          const argument = node.arguments[index];
          if (!argument) {
            break;
          }
          const defaultValue = defaults.positional.get(index);
          if (
            !defaultValue ||
            !Object.is(getHardcodedValue(argument), defaultValue.value)
          ) {
            break;
          }
          firstRedundantPosition = index;
        }

        for (let index = firstRedundantPosition; index < node.arguments.length; index++) {
          const argument = node.arguments[index];
          const defaultValue = defaults.positional.get(index);
          if (!argument || !defaultValue) {
            continue;
          }
          report(
            argument,
            defaultValue,
            'argument',
            index === firstRedundantPosition
              ? fixer => removeTrailingArguments(fixer, node, firstRedundantPosition)
              : undefined
          );
        }
      }

      const alignedArgumentCount =
        spreadIndex === -1 ? node.arguments.length : spreadIndex;
      node.arguments.slice(0, alignedArgumentCount).forEach((argument, index) => {
        const objectDefaults = defaults.objectProperties.get(index);
        if (argument.type === 'ObjectExpression' && objectDefaults) {
          checkObjectExpression(argument, objectDefaults);
        }
      });
    }

    function checkElement(node: ESTree.JSXOpeningElement, defaults: FunctionDefaults) {
      const propDefaults = defaults.objectProperties.get(0);
      if (!propDefaults) {
        return;
      }

      const seen = new Set<string>();
      const duplicates = new Set<string>();
      let redundantAttributes: Array<{
        attribute: ESTree.JSXAttribute;
        defaultValue: DefaultValue;
        index: number;
        name: string;
      }> = [];
      for (let index = node.attributes.length - 1; index >= 0; index--) {
        const attribute = node.attributes[index];
        if (!attribute) {
          continue;
        }
        if (attribute.type === 'JSXSpreadAttribute') {
          return;
        }
        if (attribute.name.type !== 'JSXIdentifier') {
          continue;
        }

        const name = attribute.name.name;
        if (seen.has(name)) {
          duplicates.add(name);
          continue;
        }
        seen.add(name);

        const defaultValue = propDefaults.get(name);
        if (!defaultValue) {
          continue;
        }

        if (Object.is(getJSXAttributeValue(attribute), defaultValue.value)) {
          redundantAttributes.push({attribute, defaultValue, index, name});
        }
      }

      redundantAttributes = redundantAttributes.filter(({name}) => !duplicates.has(name));
      redundantAttributes.reverse();
      const indices = redundantAttributes.map(({index}) => index);
      redundantAttributes.forEach(({attribute, defaultValue}, index) => {
        report(
          attribute,
          defaultValue,
          'prop',
          index === 0 ? fixer => removeJSXAttributes(fixer, node, indices) : undefined
        );
      });
    }

    return {
      FunctionDeclaration(node) {
        if (node.id) {
          registerFunction(node.id, node);
        }
      },

      VariableDeclarator(node) {
        if (
          node.parent.type === 'VariableDeclaration' &&
          node.parent.kind === 'const' &&
          node.id.type === 'Identifier' &&
          (node.init?.type === 'ArrowFunctionExpression' ||
            node.init?.type === 'FunctionExpression')
        ) {
          registerFunction(node.id, node.init);
        }
      },

      CallExpression(node) {
        if (node.callee.type !== 'Identifier' || !callHasHardcodedCandidate(node)) {
          return;
        }
        const variable = resolveVariable(node.callee);
        if (variable) {
          calls.push({node, variable});
        }
      },

      JSXOpeningElement(node) {
        if (
          node.name.type !== 'JSXIdentifier' ||
          node.name.name[0] !== node.name.name[0]?.toUpperCase() ||
          !elementHasHardcodedCandidate(node)
        ) {
          return;
        }
        const variable = resolveVariable(node.name);
        if (variable) {
          elements.push({node, variable});
        }
      },

      'Program:exit'() {
        for (const {node, variable} of calls) {
          if (!isStable(variable)) {
            continue;
          }
          const defaults = getDefaults(variable);
          if (defaults) {
            checkCall(node, defaults);
          }
        }
        for (const {node, variable} of elements) {
          if (!isStable(variable)) {
            continue;
          }
          const defaults = getDefaults(variable);
          if (defaults) {
            checkElement(node, defaults);
          }
        }
      },
    };
  },
});
