import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import {
  isCallExpression,
  isIdentifier,
  isNewExpression,
  isNoSubstitutionTemplateLiteral,
  isRegularExpressionLiteral,
  isStringLiteral,
  type Node,
} from "tsrs/ast";
import { describe, expect, test } from "vitest";
import { parseSource } from "../lib/generated-source.mjs";
import { packageRoot } from "./packed-package.ts";

/**
 * Lines with a regular expression that matches a URL scheme separator. The
 * repo parses URLs with `URL` (`new URL`, `URL.canParse`), not regexes.
 */
function urlRegexLines(fileName: string, source: string): number[] {
  const file = parseSource(fileName, source);
  const lines: number[] = [];
  const visit = (node: Node): void => {
    const pattern = isRegularExpressionLiteral(node)
      ? node.text
      : (isNewExpression(node) || isCallExpression(node))
          && isIdentifier(node.expression)
          && node.expression.text === "RegExp"
          && node.arguments?.[0]
          && (isStringLiteral(node.arguments[0]) || isNoSubstitutionTemplateLiteral(node.arguments[0]))
        ? node.arguments[0].text
        : undefined;
    if (pattern?.includes("://") || pattern?.includes(":\\/\\/")) {
      lines.push(file.getLineAndCharacterOfPosition(node.getStart()).line + 1);
    }
    node.forEachChild(visit);
  };
  visit(file);
  return lines;
}

const SOURCE_EXTENSIONS = [".ts", ".mts", ".cts", ".js", ".mjs", ".cjs"];

describe("URL parsing", () => {
  test.each([
    ["a regex literal", "const r = /^(https?:\\/\\/[^/]*)/;", [1]],
    ["a RegExp constructor", 'const r = new RegExp("^https://");', [1]],
    ["a path-only regex", "const r = /\\/api\\/0\\//;", []],
    ["URL parsing", 'const { origin } = new URL("https://sentry.io/api/0");', []],
  ])("flags %s", (_, source, lines) => {
    expect(urlRegexLines("example.ts", source)).toEqual(lines);
  });

  test("the repo parses URLs with URL, not regexes", () => {
    const files = execFileSync("git", ["ls-files"], { cwd: packageRoot, encoding: "utf8" })
      .split("\n")
      .filter(file => SOURCE_EXTENSIONS.some(extension => file.endsWith(extension)));
    const offenders = files.flatMap(file =>
      urlRegexLines(file, readFileSync(`${packageRoot}/${file}`, "utf8")).map(line => `${file}:${line}`),
    );
    expect(offenders).toEqual([]);
  });
});
