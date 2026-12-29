/**
 * Helpers for the build steps in scripts/, which read and patch the files
 * Hey API generates into src/. Each patch fails closed, so a generator
 * upgrade cannot silently drop it.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { NodeFlags, SyntaxKind, TokenFlags, isVariableStatement } from "tsrs/ast";
import * as factory from "tsrs/ast/factory";
import { API } from "tsrs/sync";

// One compiler process serves every step; it exits with this one.
const api = new API();
const emitContext = api.printer.createEmitContext();

/** The absolute path of `name` under src/. */
export const srcPath = name => fileURLToPath(new URL(`../src/${name}`, import.meta.url));

/** Replace the one match of `before`, a string or a RegExp, or throw. */
export function replaceOnce(source, before, after) {
  const matches = typeof before === "string"
    ? source.split(before).length - 1
    : [...source.matchAll(new RegExp(before.source, "g"))].length;
  if (matches !== 1) {
    throw new Error(`Generated code changed: expected one match, got ${matches}: ${before}`);
  }
  return source.replace(before, () => after);
}

/** Rewrite src/`name` with `transform(source, name)`. */
export function update(name, transform) {
  const path = srcPath(name);
  writeFileSync(path, transform(readFileSync(path, "utf8"), name));
}

// Several steps read the same files, and the largest are megabytes. Keep each
// file's last parse and use it again until its text changes.
const parsed = new Map();

/** Parse `text` as the TypeScript or JavaScript file `name`, which need not exist. */
export function parseSource(name, text) {
  const last = parsed.get(name);
  if (last?.text === text) return last.source;
  // Nodes stay readable after the lease; only the compiler's copy is released.
  using lease = api.createSourceFile(name, text);
  parsed.set(name, { text, source: lease.sourceFile });
  return lease.sourceFile;
}

/** Parse src/`name`, keeping its text for position-based edits. */
export function parse(name) {
  const path = srcPath(name);
  const text = readFileSync(path, "utf8");
  return { path, text, source: parseSource(path, text) };
}

/** The top-level variable declarations in `source`, or only the exported ones. */
export const variables = (source, { exported = false } = {}) =>
  source.statements
    .filter(statement => isVariableStatement(statement) &&
      (!exported || statement.modifiers?.some(modifier => modifier.kind === SyntaxKind.ExportKeyword)))
    .flatMap(statement => [...statement.declarationList.declarations]);

/** The text of `source`, a parsed file, with `statements` in place of its own. */
export const printSource = (source, statements) =>
  api.printer.printFile(factory.updateSourceFile(source, statements, source.endOfFileToken), { emitContext });

/**
 * Write src/`name` from TypeScript AST `statements`, printed by the compiler,
 * so generated modules are built from nodes rather than source strings.
 */
export function writeSource(name, statements) {
  const path = srcPath(name);
  writeFileSync(path, printSource(parseSource(path, ""), statements));
}

/** Put a comment before `node`, which `writeSource` prints. `text` excludes the delimiters. */
export function comment(node, text, { kind = SyntaxKind.MultiLineCommentTrivia, newLine = true } = {}) {
  emitContext.addSyntheticLeadingComment(node, kind, text, newLine, false);
  return node;
}

/** Attach the JSDoc comment `text` to `node`: one line, or a block for an array of lines. */
export const documented = (node, text) =>
  comment(node, Array.isArray(text) ? ["*", ...text.map(line => ` * ${line}`), " "].join("\n") : `* ${text} `);

export const string = text => factory.createStringLiteral(text, TokenFlags.None);

export const typeReference = name => factory.createTypeReferenceNode(factory.createIdentifier(name));

export const exportModifier = () => factory.createToken(SyntaxKind.ExportKeyword);

/** `const name: type = initializer;` */
export const constant = (name, initializer, { type, modifiers } = {}) =>
  factory.createVariableStatement(
    modifiers,
    factory.createVariableDeclarationList(
      [factory.createVariableDeclaration(factory.createIdentifier(name), undefined, type, initializer)],
      NodeFlags.Const,
    ),
  );

/** `export const name: type = initializer;` */
export const exportConstant = (name, initializer, type) =>
  constant(name, initializer, { type, modifiers: [exportModifier()] });

/** `value as const` */
export const asConst = value => factory.createAsExpression(value, typeReference("const"));

export const importSpecifier = (name, { typeOnly = false } = {}) =>
  factory.createImportSpecifier(typeOnly, undefined, factory.createIdentifier(name));

/** `import { … } from "module";`, or `import type { … }` when `typeOnly`. */
export const importNamed = (specifiers, module, { typeOnly = false } = {}) =>
  factory.createImportDeclaration(
    undefined,
    factory.createImportClause(typeOnly ? SyntaxKind.TypeKeyword : undefined, undefined, factory.createNamedImports(specifiers)),
    string(module),
  );

/** `export { names } from "module";`, or `export type { … }` when `typeOnly`. */
export const exportNamed = (names, module, { typeOnly = false } = {}) =>
  factory.createExportDeclaration(
    undefined,
    typeOnly,
    factory.createNamedExports(names.map(name => factory.createExportSpecifier(false, undefined, factory.createIdentifier(name)))),
    string(module),
  );

/**
 * Apply `{ start, end, text }` replacements, which must not overlap, in one
 * pass. Insertions at the same position land in reverse order.
 */
export function edit(source, changes) {
  const ordered = changes
    .map((change, index) => ({ ...change, index }))
    .sort((a, b) => a.start - b.start || b.index - a.index);
  const parts = [];
  let last = 0;
  for (const { start, end, text } of ordered) {
    if (start < last) throw new Error(`Overlapping edits at ${start}`);
    parts.push(source.slice(last, start), text);
    last = end;
  }
  parts.push(source.slice(last));
  return parts.join("");
}
