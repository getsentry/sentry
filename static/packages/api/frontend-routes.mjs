/**
 * Generate `ApiRoutes` for the Sentry frontend: every operation in Sentry's
 * internal API spec, published or not. It has the shape of the `ApiRoutes` that
 * @sentry/api exports, which only has the published ones.
 *
 * `make build-internal-api-contracts` builds the spec and runs this. Usage:
 *
 *   node frontend-routes.mjs [--spec <path>] [--output <path>]
 *
 * --spec    the internal spec (default .artifacts/internal-api-docs/openapi.json)
 * --output  the generated module (default static/app/utils/api/apiRoutes.generated.ts)
 *
 * Paths are relative to the repository root.
 */

import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { parseArgs } from "node:util";
import { SyntaxKind, isIdentifier, isTypeAliasDeclaration, isTypeReferenceNode } from "tsrs/ast";
import * as factory from "tsrs/ast/factory";
import { parseSource, printSource } from "./lib/generated-source.mjs";
import { generateTypes } from "./lib/hey-api.mjs";
import { normalizeSpec } from "./lib/normalize-spec.mjs";
import { parseSdkOperations } from "./lib/sdk-operations.mjs";
import { declaredTypes, routeMapInterface } from "./scripts/generate-api-routes.mjs";

const repositoryRoot = fileURLToPath(new URL("../../../", import.meta.url));

/** The type aliases of `source` that `names` refer to, directly or through each other. */
function reachableTypes(source, names) {
  const aliases = new Map(
    source.statements.filter(statement => isTypeAliasDeclaration(statement)).map(statement => [statement.name.text, statement]),
  );
  const reached = new Set();
  const queue = [...names];
  const collect = node => {
    if (isTypeReferenceNode(node) && isIdentifier(node.typeName)) queue.push(node.typeName.text);
    node.forEachChild(collect);
  };
  while (queue.length > 0) {
    const name = queue.pop();
    if (reached.has(name) || !aliases.has(name)) continue;
    reached.add(name);
    collect(aliases.get(name));
  }
  return reached;
}

/** The file header, which goes above the route map's doc comment. */
const HEADER = [
  "GENERATED FILE. Do not edit manually.",
  "To update it run `make build-internal-api-contracts`.",
  "",
  "The request and response types of Sentry's API operations, from its internal",
  "API spec: every published endpoint, and the unpublished ones that declare a",
  "schema. `apiContracts.ts` keys them by frontend route.",
  "",
  "DEPLOYMENT: This is safe to deploy alongside backend changes.",
];

/**
 * Print `routes`, followed by the types it needs from types.gen.ts in
 * `source`, unexported. The printer reads doc comments from the text of the
 * file it prints, so printing into an empty one drops Hey API's. They are more
 * than half of the output, and would make rewording an endpoint's description
 * change this file.
 */
function printModule(source, routes, typeNames) {
  const reached = reachableTypes(source, typeNames);
  const types = source.statements
    .filter(statement => isTypeAliasDeclaration(statement) && reached.has(statement.name.text))
    .map(statement =>
      factory.updateTypeAliasDeclaration(
        statement,
        statement.modifiers?.filter(modifier => modifier.kind !== SyntaxKind.ExportKeyword),
        statement.name,
        statement.typeParameters,
        statement.type,
      ));
  return printSource(parseSource("apiRoutes.generated.ts", ""), [routes, ...types]);
}

export async function generateFrontendRoutes({ spec, output }) {
  const scratch = mkdtempSync(join(tmpdir(), "sentry-api-frontend-"));
  try {
    normalizeSpec(spec, join(scratch, "openapi-normalized.json"));
    await generateTypes(join(scratch, "openapi-normalized.json"), join(scratch, "src"));

    const operations = parseSdkOperations(readFileSync(join(scratch, "src/sdk.gen.ts"), "utf8"));
    const typesPath = join(scratch, "src/types.gen.ts");
    const types = parseSource(typesPath, readFileSync(typesPath, "utf8"));
    const { declaration, typeNames, paths } = routeMapInterface(operations, declaredTypes(types), "ApiRoutes", HEADER, [
      "Every operation by canonical path (relative to `/api/0`) and HTTP method: its",
      "function name, request `data`, and status-keyed `responses` and `errors`.",
    ]);
    writeFileSync(output, printModule(types, declaration, typeNames));
    console.log(`frontend-routes: ${operations.length} operations on ${paths} paths in ${output}`);
  } finally {
    rmSync(scratch, { recursive: true, force: true });
  }
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const { values } = parseArgs({
    options: {
      spec: { type: "string", default: ".artifacts/internal-api-docs/openapi.json" },
      output: { type: "string", default: "static/app/utils/api/apiRoutes.generated.ts" },
    },
  });
  await generateFrontendRoutes({
    spec: resolve(repositoryRoot, values.spec),
    output: resolve(repositoryRoot, values.output),
  });
}
