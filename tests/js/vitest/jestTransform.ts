import MagicString from 'magic-string';
import {parseSync, type ESTree} from 'vite';

const MOCK_METHODS = new Set(['mock', 'doMock', 'unmock', 'dontMock']);

type LoadKind = 'import' | 'importActual';

interface Loaded {
  kind: LoadKind;
  name: string;
  specifier: string;
}

function isNode(value: unknown): value is ESTree.Node {
  return (
    typeof value === 'object' &&
    value !== null &&
    'type' in value &&
    typeof value.type === 'string'
  );
}

function walk(
  node: ESTree.Node,
  visit: (node: ESTree.Node, ancestors: ESTree.Node[]) => boolean,
  ancestors: ESTree.Node[] = []
) {
  if (!visit(node, ancestors)) {
    return;
  }
  const path = [...ancestors, node];
  for (const [key, value] of Object.entries(node)) {
    if (key === 'parent') {
      continue;
    }
    for (const child of Array.isArray(value) ? value : [value]) {
      if (isNode(child)) {
        walk(child, visit, path);
      }
    }
  }
}

type FunctionNode = ESTree.ArrowFunctionExpression | ESTree.Function;

const isFunction = (node: ESTree.Node): node is FunctionNode =>
  node.type === 'ArrowFunctionExpression' ||
  node.type === 'FunctionExpression' ||
  node.type === 'FunctionDeclaration';

const TEST_FUNCTIONS = new Set([
  'it',
  'test',
  'beforeEach',
  'afterEach',
  'beforeAll',
  'afterAll',
]);

function enclosingTestCallback(ancestors: ESTree.Node[]) {
  const index = ancestors.findLastIndex(isFunction);
  const callback = ancestors[index];
  const call = ancestors[index - 1];
  if (!callback || !isFunction(callback) || call?.type !== 'CallExpression') {
    return null;
  }
  const callee =
    call.callee.type === 'MemberExpression' ? call.callee.object : call.callee;
  return callee.type === 'Identifier' &&
    TEST_FUNCTIONS.has(callee.name) &&
    call.arguments.some(argument => argument === callback)
    ? callback
    : null;
}

function jestMethod(node: ESTree.Node): string | null {
  if (node.type !== 'CallExpression') {
    return null;
  }
  const {callee} = node;
  return callee.type === 'MemberExpression' &&
    !callee.computed &&
    callee.object.type === 'Identifier' &&
    callee.object.name === 'jest'
    ? callee.property.name
    : null;
}

const isRequire = (node: ESTree.Node) =>
  node.type === 'CallExpression' &&
  node.callee.type === 'Identifier' &&
  node.callee.name === 'require' &&
  node.arguments.length === 1;

function literal(node: ESTree.Node | undefined) {
  return node?.type === 'Literal' && typeof node.value === 'string' ? node.value : null;
}

// Factories become async because Vitest can only load modules asynchronously.
export function transformJest(code: string, id: string, runtime: string) {
  const isTestCode = /\.(spec|test)\.[jt]sx?$|\/__mocks__\/|\/tests\/js\//.test(id);
  if (!/\bjest\s*\./.test(code) && !(isTestCode && /[^.\w]require\(/.test(code))) {
    return null;
  }
  const {program, errors} = parseSync(id, code, {
    lang: id.endsWith('x') ? 'tsx' : 'ts',
    sourceType: 'module',
  });
  if (errors.length > 0) {
    throw new Error(`jestTransform could not parse ${id}: ${errors[0]!.message}`);
  }

  const s = new MagicString(code);
  const topLevelLoads = new Map<string, Loaded>();
  let counter = 0;

  // Only `requireActual` skips mocks. The others must return what imports see.
  const loadKind = (node: ESTree.Node): LoadKind | null => {
    const method = jestMethod(node);
    if (method === 'requireActual') {
      return 'importActual';
    }
    if (method === 'requireMock' || (isTestCode && isRequire(node))) {
      return 'import';
    }
    return null;
  };

  const replaceLoads = (root: ESTree.Node, loads: Map<string, Loaded>) => {
    walk(root, node => {
      const kind = loadKind(node);
      if (kind === null || node.type !== 'CallExpression') {
        return true;
      }
      const specifier = literal(node.arguments[0]);
      if (specifier === null) {
        throw new Error(`jestTransform: non-literal ${kind} in ${id}`);
      }
      const key = `${kind}:${specifier}`;
      const loaded = loads.get(key) ?? {kind, name: `__loaded_${counter++}`, specifier};
      loads.set(key, loaded);
      s.overwrite(node.start, node.end, loaded.name);
      return false;
    });
  };

  const preload = (loads: Map<string, Loaded>) =>
    Array.from(loads.values(), ({kind, name, specifier}) => {
      const load = kind === 'import' ? 'import' : 'vi.importActual';
      return `const ${name} = __jestCompat.actual(await ${load}(${JSON.stringify(specifier)}));`;
    }).join('');

  const importRuntime = `const {__jestCompat} = await import(${JSON.stringify(runtime)});`;

  // After these, a require() must run when it's called. Inside a test or hook,
  // making the callback async lets it import in place.
  const usesModuleRegistry = /\bjest\.(doMock|resetModules)\b/.test(code);
  const madeAsync = new Set<FunctionNode>();
  const importInPlace = (node: ESTree.CallExpression, callback: FunctionNode) => {
    const kind = loadKind(node);
    const specifier = literal(node.arguments[0]);
    if (specifier === null) {
      throw new Error(`jestTransform: non-literal ${kind} in ${id}`);
    }
    const load = kind === 'import' ? 'import' : 'vi.importActual';
    s.overwrite(
      node.start,
      node.end,
      `(await import(${JSON.stringify(runtime)})).__jestCompat.actual(await ${load}(${JSON.stringify(specifier)}))`
    );
    if (!callback.async && !madeAsync.has(callback)) {
      madeAsync.add(callback);
      s.appendLeft(callback.start, 'async ');
    }
  };

  walk(program, (node, ancestors) => {
    const method = jestMethod(node);
    if (method !== null && MOCK_METHODS.has(method) && node.type === 'CallExpression') {
      // Vitest hoists vi.unmock() to the top of the file, wherever it is.
      const isTopLevel = ancestors.length === 2;
      const vitestMethod =
        method === 'dontMock' || (method === 'unmock' && !isTopLevel)
          ? 'doUnmock'
          : method;
      s.overwrite(node.callee.start, node.callee.end, `vi.${vitestMethod}`);
      const factory = node.arguments[1];
      if (!factory) {
        return false;
      }
      if (
        factory.type !== 'ArrowFunctionExpression' &&
        factory.type !== 'FunctionExpression'
      ) {
        throw new Error(`jestTransform: unsupported mock factory in ${id}`);
      }
      const loads = new Map<string, Loaded>();
      replaceLoads(factory, loads);
      s.appendLeft(
        factory.start,
        `async () => {${importRuntime}${preload(loads)}return __jestCompat.factory((`
      );
      s.appendRight(factory.end, `)());}`);
      const options = node.arguments[2];
      if (options) {
        s.remove(factory.end, options.end);
      }
      return false;
    }
    if (loadKind(node) !== null && node.type === 'CallExpression') {
      const callback = usesModuleRegistry ? enclosingTestCallback(ancestors) : null;
      if (callback) {
        importInPlace(node, callback);
      } else {
        replaceLoads(node, topLevelLoads);
      }
      return false;
    }
    return true;
  });

  if (topLevelLoads.size > 0) {
    const lastImport = program.body.findLast(node => node.type === 'ImportDeclaration');
    s.appendRight(
      lastImport?.end ?? program.hashbang?.end ?? 0,
      `\n;${importRuntime}${preload(topLevelLoads)}`
    );
  }
  return {code: s.toString(), map: s.generateMap({hires: 'boundary', source: id})};
}
