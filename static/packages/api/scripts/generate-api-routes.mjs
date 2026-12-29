/**
 * Generate `ApiRoutes`, a type-only map from each canonical path and HTTP
 * method to its operation's generated types, so callers that build requests
 * from a path, such as the Sentry frontend, can infer inputs and responses
 * without importing an operation function.
 */

import { readFileSync } from "node:fs";
import { isTypeAliasDeclaration } from "tsrs/ast";
import * as factory from "tsrs/ast/factory";
import {
  documented,
  exportModifier,
  importNamed,
  importSpecifier,
  parse,
  srcPath,
  string,
  typeReference,
  writeSource,
} from "../lib/generated-source.mjs";
import { parseSdkOperations } from "../lib/sdk-operations.mjs";

/** A property named `name`, quoted only when it isn't an identifier. */
const property = (name, type) =>
  factory.createPropertySignatureDeclaration(
    undefined,
    /^[A-Za-z_$][\w$]*$/.test(name) ? factory.createIdentifier(name) : string(name),
    undefined,
    type,
  );

/**
 * Build the route map interface `name` from the SDK's operations and the names
 * of the type aliases in types.gen.ts.
 * @param {{functionName: string, dataType: string, method: string, path: string}[]} operations
 * @param {Set<string>} declared The type aliases types.gen.ts declares.
 * @param {string} name The interface's name.
 * @param {...string[]} comments The lines of each doc comment above it, in order.
 */
export function routeMapInterface(operations, declared, name, ...comments) {
  const typeNames = new Set();
  const use = (typeName) => {
    if (!declared.has(typeName)) return undefined;
    typeNames.add(typeName);
    return typeReference(typeName);
  };

  /** Each path's methods, in SDK order. */
  const routes = new Map();
  for (const { functionName, dataType, method, path } of operations) {
    const typeBase = dataType.replace(/Data$/, "");
    const data = use(dataType);
    const responses = use(`${typeBase}Responses`);
    if (!data || !responses) {
      throw new Error(`generate-api-routes: ${functionName} has no ${data ? "Responses" : "Data"} type`);
    }
    const entry = factory.createTypeLiteralNode([
      property("operation", factory.createLiteralTypeNode(string(functionName))),
      property("data", data),
      property("responses", responses),
      // Operations that document no error responses get an empty map.
      property("errors", use(`${typeBase}Errors`) ?? factory.createTypeLiteralNode([])),
    ]);
    if (!routes.has(path)) routes.set(path, []);
    routes.get(path).push(property(method, entry));
  }

  const declaration = factory.createInterfaceDeclaration(
    [exportModifier()],
    factory.createIdentifier(name),
    undefined,
    undefined,
    [...routes].map(([path, methods]) => property(path, factory.createTypeLiteralNode(methods))),
  );
  for (const lines of comments) documented(declaration, lines);
  return { declaration, typeNames: [...typeNames].sort(), paths: routes.size };
}

/** The type aliases a parsed types.gen.ts declares. */
export const declaredTypes = (source) =>
  new Set(
    source.statements
      .filter((statement) => isTypeAliasDeclaration(statement))
      .map((statement) => statement.name.text),
  );

export function emit() {
  const operations = parseSdkOperations(readFileSync(srcPath("sdk.gen.ts"), "utf8"));
  const { declaration, typeNames, paths } = routeMapInterface(
    operations,
    declaredTypes(parse("types.gen.ts").source),
    "ApiRoutes",
    [
      "Every operation by canonical path (relative to `API_BASE_PATH`) and HTTP",
      "method: its function name, request `data`, and status-keyed `responses`",
      "and `errors`. Type-only, so importing it adds no runtime code.",
    ],
  );

  writeSource("api-routes.gen.ts", [
    importNamed(typeNames.map((name) => importSpecifier(name)), "./types.gen.ts", { typeOnly: true }),
    declaration,
  ]);
  console.log(`generate-api-routes: ${operations.length} operations on ${paths} paths`);
}
