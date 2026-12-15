/**
 * Export every scope a Sentry token can hold, from the spec's `SentryApiScope`
 * component. Operations list only the scopes their endpoints accept, minus the
 * granular ones, so clients can't collect the full list from them.
 */
import ts from "typescript";
import { writeSource } from "../lib/generated-source.mjs";

const { factory } = ts;

const COMPONENT = "SentryApiScope";

export function emit({ sourceSpec }) {
  const scopes = sourceSpec.components?.schemas?.[COMPONENT]?.enum;
  if (!Array.isArray(scopes) || scopes.length === 0 || scopes.some((scope) => typeof scope !== "string")) {
    throw new Error(`The spec has no ${COMPONENT} component with a string enum`);
  }

  writeSource("scopes.gen.ts", [
    ts.addSyntheticLeadingComment(
      factory.createVariableStatement(
        [factory.createModifier(ts.SyntaxKind.ExportKeyword)],
        factory.createVariableDeclarationList(
          [
            factory.createVariableDeclaration(
              "SENTRY_SCOPES",
              undefined,
              undefined,
              factory.createAsExpression(
                factory.createArrayLiteralExpression(scopes.map((scope) => factory.createStringLiteral(scope))),
                factory.createTypeReferenceNode("const"),
              ),
            ),
          ],
          ts.NodeFlags.Const,
        ),
      ),
      ts.SyntaxKind.MultiLineCommentTrivia,
      `* Every scope a Sentry token can hold, sorted, from the spec's \`${COMPONENT}\` component. `,
      true,
    ),
    ts.addSyntheticLeadingComment(
      factory.createTypeAliasDeclaration(
        [factory.createModifier(ts.SyntaxKind.ExportKeyword)],
        "SentryScope",
        undefined,
        factory.createIndexedAccessTypeNode(
          factory.createTypeQueryNode(factory.createIdentifier("SENTRY_SCOPES")),
          factory.createKeywordTypeNode(ts.SyntaxKind.NumberKeyword),
        ),
      ),
      ts.SyntaxKind.MultiLineCommentTrivia,
      "* A scope a Sentry token can hold. ",
      true,
    ),
  ]);
  console.log(`generate-scopes: ${scopes.length} scopes`);
}
