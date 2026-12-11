/**
 * Extracts translatable strings from the frontend into build/javascript.po.
 *
 * `make merge-locale-catalogs` merges that file into the Django catalog sent to
 * Transifex. po-catalog-loader only ships a translation to the frontend when
 * one of its references is a JS/TS file, so every entry keeps its `file:line`
 * references.
 */
import {readFile, writeFile} from 'node:fs/promises';
import path from 'node:path';

import {ATTRIBUTE_SEARCH_METADATA} from '@sentry/conventions/attributes/search';
import {po} from 'gettext-parser';
import type {GetTextTranslations} from 'gettext-parser';
import {glob} from 'tinyglobby';
import {
  getLeadingCommentRanges,
  isCallExpression,
  isIdentifier,
  isNoSubstitutionTemplateLiteral,
  isPropertyAccessExpression,
  isStringLiteral,
} from 'tsrs/ast';
import type {CallExpression, Node, SourceFile} from 'tsrs/ast';
import {API} from 'tsrs/sync';

const ROOT = path.dirname(import.meta.dirname);
const OUTPUT_FILE = 'build/javascript.po';

interface ArgumentPositions {
  msgid: number;
  msgctxt?: number;
  msgidPlural?: number;
}

// Translation functions matched by name, with the positions of their string
// arguments. `t`, `tn` and `tct` come from sentry/locale and `pgettext` from
// the scraps Translation helpers. `gettext` and `ngettext` only match method
// calls on the Gettext class (`i18n.gettext(...)`). `td` is left out on
// purpose: its strings are the attribute briefs added below.
const FUNCTIONS = new Map<string, ArgumentPositions>([
  ['t', {msgid: 0}],
  ['tn', {msgid: 0, msgidPlural: 1}],
  ['tct', {msgid: 0}],
  ['gettext', {msgid: 0}],
  ['ngettext', {msgid: 0, msgidPlural: 1}],
  ['pgettext', {msgctxt: 0, msgid: 1}],
]);

// Matches a call like `t(` or `tn (` in the raw text. Most files make no
// translation calls, and this skips them without building an AST.
const CALL_PATTERN = new RegExp(
  String.raw`\b(?:${[...FUNCTIONS.keys()].join('|')})\s*\(`
);

interface Entry {
  msgctxt: string;
  msgid: string;
  msgidPlural: string | undefined;
  references: Set<string>;
  translatorComments: Set<string>;
}

function getArgumentPositions(call: CallExpression) {
  const callee = call.expression;
  if (isIdentifier(callee)) {
    return FUNCTIONS.get(callee.text);
  }
  // Method calls too: scraps calls `snapshot.messages.t('%s ago', ...)`.
  if (isPropertyAccessExpression(callee) && isIdentifier(callee.name)) {
    return FUNCTIONS.get(callee.name.text);
  }
  return undefined;
}

// Only plain string literals can be extracted; anything computed is skipped.
function getStringArgument(call: CallExpression, index: number | undefined) {
  if (index === undefined) {
    return undefined;
  }
  const arg = call.arguments[index];
  if (arg && (isStringLiteral(arg) || isNoSubstitutionTemplateLiteral(arg))) {
    return arg.text;
  }
  return undefined;
}

// `// translators: ...` or `/* translators: ... */` directly before a node.
function getTranslatorComment(node: Node, text: string) {
  const comments: string[] = [];
  for (const {pos, end} of getLeadingCommentRanges(text, node.getFullStart()) ?? []) {
    const comment = text.slice(pos, end);
    const body = comment.startsWith('//') ? comment.slice(2) : comment.slice(2, -2);
    const match = /^\s*translators:\s*(.*?)\s*$/im.exec(body);
    if (match?.[1]) {
      comments.push(match[1]);
    }
  }
  return comments.join('\n');
}

function addCall(
  entries: Map<string, Entry>,
  call: CallExpression,
  sourceFile: SourceFile,
  file: string
) {
  const positions = getArgumentPositions(call);
  if (!positions) {
    return;
  }
  const msgid = getStringArgument(call, positions.msgid);
  if (!msgid) {
    return;
  }

  const msgctxt = getStringArgument(call, positions.msgctxt) ?? '';
  // \u0004 is gettext's separator between a context and its msgid.
  const entry = entries.getOrInsertComputed(`${msgctxt}\u0004${msgid}`, () => ({
    msgctxt,
    msgid,
    msgidPlural: undefined,
    references: new Set(),
    translatorComments: new Set(),
  }));
  entry.msgidPlural ??= getStringArgument(call, positions.msgidPlural);

  const {line} = sourceFile.getLineAndCharacterOfPosition(call.getStart(sourceFile));
  entry.references.add(`${file}:${line + 1}`);

  // The comment usually sits before the statement holding the call.
  const translatorComment =
    getTranslatorComment(call, sourceFile.text) ||
    getTranslatorComment(call.parent, sourceFile.text);
  if (translatorComment) {
    entry.translatorComments.add(translatorComment);
  }
}

async function extractEntries(files: string[]) {
  const entries = new Map<string, Entry>();
  let parsedFiles = 0;

  using api = new API({cwd: ROOT});
  for (const file of files) {
    const text = await readFile(path.join(ROOT, file), 'utf8');
    if (!CALL_PATTERN.test(text)) {
      continue;
    }

    using retained = api.createSourceFile(file, text);
    const {sourceFile} = retained;
    const visit = (node: Node) => {
      if (isCallExpression(node)) {
        addCall(entries, node, sourceFile, file);
      }
      node.forEachChild(visit);
    };
    visit(sourceFile);
    parsedFiles++;
  }

  console.log(
    `Parsed ${parsedFiles.toLocaleString()} of ${files.length.toLocaleString()} files`
  );
  return entries;
}

function toTranslations(entries: Map<string, Entry>) {
  const translations: GetTextTranslations['translations'] = {'': {}};

  for (const entry of entries.values()) {
    const {msgctxt, msgid, msgidPlural} = entry;
    translations[msgctxt] ??= {};
    // gettext-parser leaves out empty fields, such as the default '' context
    // or a missing plural.
    translations[msgctxt][msgid] = {
      msgctxt,
      msgid,
      msgid_plural: msgidPlural,
      // One empty string per plural form in the Plural-Forms header.
      msgstr: msgidPlural ? ['', ''] : [''],
      comments: {
        reference: [...entry.references].sort().join('\n'),
        translator: [...entry.translatorComments].join('\n'),
      },
    };
  }

  const defaultContext = translations['']!;
  for (const [attribute, {brief}] of Object.entries(ATTRIBUTE_SEARCH_METADATA)) {
    if (brief && !Object.hasOwn(defaultContext, brief)) {
      defaultContext[brief] = {
        msgid: brief,
        msgstr: [''],
        comments: {
          extracted: `Attribute \`${attribute}\` metadata description from @sentry/conventions/attributes/search`,
        },
      };
    }
  }

  return translations;
}

const files = await glob('static/**/*.{js,jsx,ts,tsx}', {
  cwd: ROOT,
  ignore: ['**/node_modules/**'],
});
// glob's order isn't guaranteed, and entries that share a msgid (in different
// contexts) come out in the order they're found: the .po sort only compares
// msgids.
files.sort();
const translations = toTranslations(await extractEntries(files));

const catalog: GetTextTranslations = {
  charset: 'UTF-8',
  headers: {
    'content-type': 'text/plain; charset=UTF-8',
    'plural-forms': 'nplurals=2; plural=(n!=1)',
  },
  translations,
};
await writeFile(path.join(ROOT, OUTPUT_FILE), po.compile(catalog, {sort: true}));

const count = Object.keys(translations['']!).length;
console.log(
  `Successfully wrote ${count.toLocaleString()} translations to ${OUTPUT_FILE}`
);
