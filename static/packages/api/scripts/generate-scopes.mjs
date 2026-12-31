/**
 * Export every scope a Sentry token can hold, from the spec's `SentryApiScope`
 * component. Operations list only the scopes their endpoints accept, minus the
 * granular ones, so clients can't collect the full list from them.
 */
import { SyntaxKind } from "tsrs/ast";
import * as factory from "tsrs/ast/factory";
import { asConst, documented, exportConstant, exportModifier, string, writeSource } from "../lib/generated-source.mjs";

const COMPONENT = "SentryApiScope";

export function emit({ sourceSpec }) {
  const scopes = sourceSpec.components?.schemas?.[COMPONENT]?.enum;
  if (!Array.isArray(scopes) || scopes.length === 0 || scopes.some((scope) => typeof scope !== "string")) {
    throw new Error(`The spec has no ${COMPONENT} component with a string enum`);
  }

  writeSource("scopes.gen.ts", [
    documented(
      exportConstant("SENTRY_SCOPES", asConst(factory.createArrayLiteralExpression(scopes.map(string)))),
      `Every scope a Sentry token can hold, sorted, from the spec's \`${COMPONENT}\` component.`,
    ),
    documented(
      factory.createTypeAliasDeclaration(
        [exportModifier()],
        factory.createIdentifier("SentryScope"),
        undefined,
        factory.createIndexedAccessTypeNode(
          factory.createTypeQueryNode(factory.createIdentifier("SENTRY_SCOPES")),
          factory.createKeywordTypeNode(SyntaxKind.NumberKeyword),
        ),
      ),
      "A scope a Sentry token can hold.",
    ),
  ]);
  console.log(`generate-scopes: ${scopes.length} scopes`);
}
