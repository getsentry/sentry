/**
 * Generate `InternalApiRoutes` for the Sentry frontend: the `ApiRoutes` entries
 * of every operation in Sentry's internal API spec that the frontend's version
 * of @sentry/api doesn't have. Those are the unpublished operations, and
 * published ones that are newer than that release. The frontend reads its
 * other routes from `ApiRoutes`.
 *
 * `make build-internal-api-contracts` builds the spec and runs this. Usage:
 *
 *   node internal-routes.mjs [--spec <path>] [--output <path>] [--consumer <dir>]
 *
 * --spec      the internal spec (default .artifacts/internal-api-docs/openapi.json)
 * --output    the generated module (default static/app/utils/api/internalApiRoutes.generated.ts)
 * --consumer  the package whose @sentry/api to compare with (default static/app)
 *
 * Paths are relative to the repository root.
 */

import { mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { parseArgs } from "node:util";
import ts from "typescript";
import { generateTypes } from "./lib/hey-api.mjs";
import { HTTP_METHODS } from "./lib/http-methods.mjs";
import { normalizeSpec } from "./lib/normalize-spec.mjs";
import { parseSdkOperations } from "./lib/sdk-operations.mjs";
import { declaredTypes, routeMapInterface } from "./scripts/generate-api-routes.mjs";

const { factory } = ts;
const repositoryRoot = fileURLToPath(new URL("../../../", import.meta.url));

/** The `METHOD /path` of every operation in the @sentry/api that `consumer` depends on. */
export async function consumerOperations(consumer) {
  const packageDir = realpathSync(join(consumer, "node_modules/@sentry/api"));
  const { exports } = JSON.parse(readFileSync(join(packageDir, "package.json"), "utf8"));
  const { operations } = await import(pathToFileURL(join(packageDir, exports["./operations"].import)).href);
  return new Set(operations.map(({ method, path }) => `${method.toUpperCase()} ${path}`));
}

/**
 * Remove the operations whose `METHOD /path` is in `exclude`, then the
 * components nothing left refers to.
 */
export function withoutOperations(spec, exclude) {
  for (const [path, item] of Object.entries(spec.paths)) {
    for (const method of Object.keys(item).filter(key => HTTP_METHODS.has(key))) {
      if (exclude.has(`${method.toUpperCase()} ${path}`)) delete item[method];
    }
    if (!Object.keys(item).some(key => HTTP_METHODS.has(key))) delete spec.paths[path];
  }

  const referenced = new Set();
  const visit = node => {
    if (Array.isArray(node)) return node.forEach(visit);
    if (typeof node !== "object" || node === null) return;
    const ref = node.$ref;
    if (typeof ref === "string" && ref.startsWith("#/components/") && !referenced.has(ref)) {
      referenced.add(ref);
      const [, , kind, name] = ref.split("/");
      visit(spec.components?.[kind]?.[name]);
    }
    Object.values(node).forEach(visit);
  };
  visit(spec.paths);
  for (const kind of ["schemas", "parameters", "responses", "requestBodies", "examples"]) {
    for (const name of Object.keys(spec.components?.[kind] ?? {})) {
      if (!referenced.has(`#/components/${kind}/${name}`)) delete spec.components[kind][name];
    }
  }
  return spec;
}

/** The type aliases of `source` that `names` refer to, directly or through each other. */
function reachableTypes(source, names) {
  const aliases = new Map(
    source.statements.filter(ts.isTypeAliasDeclaration).map(statement => [statement.name.text, statement]),
  );
  const reached = new Set();
  const queue = [...names];
  const collect = node => {
    if (ts.isTypeReferenceNode(node) && ts.isIdentifier(node.typeName)) queue.push(node.typeName.text);
    ts.forEachChild(node, collect);
  };
  while (queue.length > 0) {
    const name = queue.pop();
    if (reached.has(name) || !aliases.has(name)) continue;
    reached.add(name);
    collect(aliases.get(name));
  }
  return reached;
}

const HEADER = [
  "*",
  " * GENERATED FILE. Do not edit manually.",
  " * To update it run `make build-internal-api-contracts`.",
  " *",
  " * The request and response types of the API operations that the app's",
  " * version of @sentry/api doesn't have, from Sentry's internal API spec:",
  " * unpublished endpoints that declare a schema, and published ones newer than",
  " * that release. `apiContracts.ts` merges them with @sentry/api's `ApiRoutes`.",
  " *",
  " * DEPLOYMENT: This is safe to deploy alongside backend changes.",
  " ",
].join("\n");

/**
 * Print `routes`, followed by the types it needs from types.gen.ts in
 * `source`, unexported. Updating the parsed file, rather than starting a new
 * one, keeps Hey API's doc comments, which the printer reads from its text.
 */
function printModule(source, routes, typeNames) {
  const reached = reachableTypes(source, typeNames);
  const statements = source.statements
    .filter(statement => ts.isTypeAliasDeclaration(statement) && reached.has(statement.name.text))
    .map(statement =>
      factory.updateTypeAliasDeclaration(
        statement,
        statement.modifiers?.filter(modifier => modifier.kind !== ts.SyntaxKind.ExportKeyword),
        statement.name,
        statement.typeParameters,
        statement.type,
      ));
  // The file header goes above the route map's doc comment, so the map comes first.
  ts.setSyntheticLeadingComments(routes, [
    { kind: ts.SyntaxKind.MultiLineCommentTrivia, text: HEADER, hasTrailingNewLine: true, pos: -1, end: -1 },
    ...(ts.getSyntheticLeadingComments(routes) ?? []),
  ]);
  return ts.createPrinter({ newLine: ts.NewLineKind.LineFeed }).printFile(
    factory.updateSourceFile(source, [routes, ...statements]),
  );
}

export async function generateInternalRoutes({ spec, output, consumer }) {
  const published = await consumerOperations(consumer);
  const filtered = withoutOperations(JSON.parse(readFileSync(spec, "utf8")), published);

  const scratch = mkdtempSync(join(tmpdir(), "sentry-api-internal-"));
  try {
    writeFileSync(join(scratch, "openapi.json"), JSON.stringify(filtered));
    normalizeSpec(join(scratch, "openapi.json"), join(scratch, "openapi-normalized.json"));
    await generateTypes(join(scratch, "openapi-normalized.json"), join(scratch, "src"));

    const operations = parseSdkOperations(readFileSync(join(scratch, "src/sdk.gen.ts"), "utf8"));
    const typesPath = join(scratch, "src/types.gen.ts");
    const types = ts.createSourceFile(typesPath, readFileSync(typesPath, "utf8"), ts.ScriptTarget.Latest, true);
    const { declaration, typeNames, paths } = routeMapInterface(operations, declaredTypes(types), "InternalApiRoutes", [
      "The operations @sentry/api doesn't have yet, by canonical path (relative to",
      "`API_BASE_PATH`) and HTTP method, in the shape of its `ApiRoutes`.",
    ]);
    writeFileSync(output, printModule(types, declaration, typeNames));
    console.log(`internal-routes: ${operations.length} operations on ${paths} paths in ${output}`);
  } finally {
    rmSync(scratch, { recursive: true, force: true });
  }
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const { values } = parseArgs({
    options: {
      spec: { type: "string", default: ".artifacts/internal-api-docs/openapi.json" },
      output: { type: "string", default: "static/app/utils/api/internalApiRoutes.generated.ts" },
      consumer: { type: "string", default: "static/app" },
    },
  });
  await generateInternalRoutes({
    spec: resolve(repositoryRoot, values.spec),
    output: resolve(repositoryRoot, values.output),
    consumer: resolve(repositoryRoot, values.consumer),
  });
}
