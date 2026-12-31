/**
 * Turn the OpenAPI descriptions that the Valibot plugin attaches as
 * `v.metadata({ description })` into Valibot's own `v.description(…)` action.
 *
 * - `v.getDescription()` and other Valibot tooling read the `description`
 *   action, not a `description` key inside `v.metadata`.
 * - Top-level schemas keep no description pipe, so their types stay as they
 *   were: `v.pick`, `v.omit`, `v.partial` and `v.required` reject piped object
 *   schemas. Their description is already in their JSDoc comment, and for
 *   responses it is often only the status text, such as "No Content".
 *
 * make-tree-shakeable.mjs applies this with its own edits, in one parse. Fails
 * closed if the generator emits a metadata shape this script does not handle.
 */
import {
  isCallExpression,
  isIdentifier,
  isObjectLiteralExpression,
  isPropertyAccessExpression,
  isPropertyAssignment,
} from "tsrs/ast";
import { variables } from "./generated-source.mjs";

/** The `v.<name>` a call expression invokes, if any. */
function valibotCall(node) {
  if (!isCallExpression(node) || !isPropertyAccessExpression(node.expression)) return;
  const { expression, name } = node.expression;
  return isIdentifier(expression) && expression.text === "v" ? name.text : undefined;
}

/**
 * The edits to valibot.gen.ts, parsed as `file`, and the calls they remove:
 * `replaced` maps each one to the node left in its place, if any.
 */
export function describeValibotSchemas(file) {
  const edits = [];
  const replaced = new Map();
  for (const { initializer: pipe } of variables(file)) {
    if (!pipe || valibotCall(pipe) !== "pipe") continue;
    const args = pipe.arguments;
    const metadata = args.at(-1);
    if (valibotCall(metadata) !== "metadata") continue;
    replaced.set(metadata, undefined);
    if (args.length === 2) {
      replaced.set(pipe, args[0]);
      edits.push(
        { start: pipe.getStart(file), end: args[0].getStart(file), text: "" },
        { start: args[0].end, end: pipe.end, text: "" },
      );
    } else {
      edits.push({ start: args.at(-2).end, end: metadata.end, text: "" });
    }
  }

  let descriptions = 0;
  const visit = node => {
    if (replaced.has(node) && !replaced.get(node)) return;
    if (valibotCall(node) === "metadata") {
      const [metadata] = node.arguments;
      const properties = metadata && isObjectLiteralExpression(metadata) ? metadata.properties : [];
      const [property] = properties;
      if (
        node.arguments.length !== 1 || properties.length !== 1
        || !isPropertyAssignment(property) || property.name.getText(file) !== "description"
      ) {
        throw new Error(`valibot.gen.ts: unexpected metadata shape: ${node.getText(file).slice(0, 80)}`);
      }
      edits.push({ start: node.getStart(file), end: node.end, text: `v.description(${property.initializer.getText(file)})` });
      descriptions++;
      return;
    }
    node.forEachChild(visit);
  };
  visit(file);
  if (descriptions === 0) {
    throw new Error("valibot.gen.ts: found no `v.metadata` descriptions; is the Valibot `metadata` option on?");
  }
  return { edits, replaced };
}
