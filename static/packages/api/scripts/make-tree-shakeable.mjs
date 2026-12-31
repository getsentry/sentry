/**
 * Keep the generated modules free of eager work at import time so bundlers can
 * drop whatever a consumer does not use.
 *
 * - Validator schemas: every top-level `v.*(…)` / `z.*(…)` call gets a
 *   `/* @__PURE__ *\/` annotation. Nested calls need their own annotation:
 *   bundlers keep the side effects of a removed pure call's arguments. One
 *   annotation covers a whole method chain (`z.number().int().optional()`),
 *   because every call in the chain starts at the same position.
 * - Default client: created on first use, so importing the SDK does not
 *   construct `Headers` (which makes Node load its fetch implementation).
 *
 * Each step fails closed so generator upgrades cannot silently undo it.
 */
import {
  isCallExpression,
  isElementAccessExpression,
  isFunctionLike,
  isIdentifier,
  isImportDeclaration,
  isNewExpression,
  isParenthesizedExpression,
  isPropertyAccessExpression,
  isVariableStatement,
} from "tsrs/ast";
import { edit, parseSource, replaceOnce, update, variables } from "../lib/generated-source.mjs";
import { describeValibotSchemas } from "../lib/valibot-descriptions.mjs";

const PURE = "/* @__PURE__ */ ";

function rootIdentifier(expression) {
  while (
    isCallExpression(expression)
    || isPropertyAccessExpression(expression)
    || isElementAccessExpression(expression)
    || isParenthesizedExpression(expression)
  ) {
    expression = expression.expression;
  }
  return isIdentifier(expression) ? expression.text : undefined;
}

/**
 * Annotate the calls on `namespace`, the validator's import. `patch` returns
 * other `edits` to make to the parsed file, and the nodes they have `replaced`.
 */
function annotateSchemaCalls(namespace, patch = () => ({ edits: [], replaced: new Map() })) {
  return (source, name) => {
    const file = parseSource(name, source);
    const { edits, replaced } = patch(file);
    const positions = new Set();
    const schemas = new Set(variables(file).flatMap(({ name }) => isIdentifier(name) ? [name.text] : []));

    const visit = node => {
      if (replaced.has(node)) {
        const replacement = replaced.get(node);
        if (replacement) visit(replacement);
        return;
      }
      // Calls inside callbacks do not run at import time; leave them alone.
      if (isFunctionLike(node)) return;
      if (isNewExpression(node)) {
        throw new Error(`${name}: unexpected top-level \`new\` expression: ${node.getText(file).slice(0, 80)}`);
      }
      if (isCallExpression(node)) {
        const root = rootIdentifier(node.expression);
        // Composite Zod request schemas reference extracted layers with
        // zOperationPath.optional() instead of repeating z.object(...).
        const optionalSchema = root && schemas.has(root)
          && isPropertyAccessExpression(node.expression)
          && node.expression.name.text === "optional";
        if (root !== namespace && !optionalSchema) {
          throw new Error(`${name}: unexpected top-level call outside \`${namespace}.*\`: ${node.getText(file).slice(0, 80)}`);
        }
        positions.add(node.getStart(file));
      }
      node.forEachChild(visit);
    };

    for (const statement of file.statements) {
      if (isImportDeclaration(statement)) continue;
      if (!isVariableStatement(statement)) {
        throw new Error(`${name}: unexpected top-level statement: ${statement.getText(file).slice(0, 80)}`);
      }
      visit(statement);
    }
    if (positions.size === 0) {
      throw new Error(`${name}: found no \`${namespace}.*\` schema calls to annotate`);
    }

    // An annotation goes before a replacement that starts at the same position.
    return edit(source, [...edits, ...[...positions].map(position => ({ start: position, end: position, text: PURE }))]);
  };
}

export function emit() {
  update("valibot.gen.ts", annotateSchemaCalls("v", describeValibotSchemas));
  update("zod.gen.ts", annotateSchemaCalls("z"));

  update("client.gen.ts", source => {
    source = replaceOnce(source,
      "import { type Client, type ClientOptions, type Config, createClient, createConfig } from './client/index.ts';",
      "import { type ClientOptions, type Config, createClient, createConfig, type PreparedClient } from './client/index.ts';");
    return replaceOnce(source,
      "export const client: Client = createClient(createConfig<ClientOptions2>());",
      `let defaultClient: PreparedClient | undefined;

/**
 * The default client used when an operation is called without \`client\`.
 * It is created on first use so importing the SDK stays free of eager work.
 */
export const client: PreparedClient = ${PURE}new Proxy({} as PreparedClient, {
  get: (_target, key) => Reflect.get((defaultClient ??= createClient(createConfig<ClientOptions2>())), key),
});`);
  });
}
