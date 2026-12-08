/**
 * Decide whether a generated 200 response is exactly `Array<...>`.
 *
 * A type that starts with `Array<` and then unions an object is not an
 * array page. Indexing that union with `[number]` does not typecheck.
 * Nested unions inside the array still count as an array page.
 */

export function isExactArrayType(typeText) {
  const trimmed = typeText.trim().replace(/;$/, "").trim();
  const open = trimmed.match(/^Array\s*</);
  if (!open) return false;

  let angle = 0;
  let brace = 0;
  let paren = 0;
  let bracket = 0;
  let quote = null;
  for (let i = open[0].length - 1; i < trimmed.length; i++) {
    const ch = trimmed[i];
    if (quote) {
      if (ch === "\\") {
        i += 1;
        continue;
      }
      if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === "`") {
      quote = ch;
      continue;
    }
    if (ch === "<") angle += 1;
    else if (ch === ">") angle -= 1;
    else if (ch === "{") brace += 1;
    else if (ch === "}") brace -= 1;
    else if (ch === "(") paren += 1;
    else if (ch === ")") paren -= 1;
    else if (ch === "[") bracket += 1;
    else if (ch === "]") bracket -= 1;
    if (angle < 0 || brace < 0 || paren < 0 || bracket < 0) return false;
    const settled = angle === 0 && brace === 0 && paren === 0 && bracket === 0;
    if (settled) return trimmed.slice(i + 1).trim() === "";
  }
  return false;
}

function readTypeExpression(source, start) {
  let angle = 0;
  let brace = 0;
  let paren = 0;
  let bracket = 0;
  let quote = null;
  for (let i = start; i < source.length; i++) {
    const ch = source[i];
    if (quote) {
      if (ch === "\\") {
        i += 1;
        continue;
      }
      if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === "`") {
      quote = ch;
      continue;
    }
    if (ch === "<") angle += 1;
    else if (ch === ">") angle -= 1;
    else if (ch === "{") brace += 1;
    else if (ch === "}") brace -= 1;
    else if (ch === "(") paren += 1;
    else if (ch === ")") paren -= 1;
    else if (ch === "[") bracket += 1;
    else if (ch === "]") bracket -= 1;
    if (ch === ";" && angle === 0 && brace === 0 && paren === 0 && bracket === 0) {
      return source.slice(start, i);
    }
  }
  return source.slice(start);
}

/**
 * Whether this responses type's 200 member is exactly an array.
 * Block comments are removed first so a JSDoc `200:` cannot win.
 */
export function declaresArrayResponse(responsesSource) {
  const stripped = responsesSource.replace(/\/\*[\s\S]*?\*\//g, "");
  const match = stripped.match(/200:\s*/);
  if (!match || match.index === undefined) return false;
  const typeText = readTypeExpression(stripped, match.index + match[0].length);
  return isExactArrayType(typeText);
}
