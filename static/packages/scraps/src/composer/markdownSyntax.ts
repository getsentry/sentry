import {IS_BOLD, IS_CODE, IS_ITALIC, IS_STRIKETHROUGH, IS_UNDERLINE} from 'lexical';

import {MarkedLexer, type Token} from '@sentry/scraps/markdown/marked';

export type MarkdownLineKind =
  | 'bullet'
  | 'code'
  | 'fence'
  | 'ordered'
  | 'quote'
  | 'rule'
  | 'text';

export interface MarkdownMarker {
  /**
   * `open` and `close` wrap an inline span, such as the `**` around bold text,
   * and show only while the caret is inside the span. `line` starts a block
   * line, such as a list bullet, and shows while the caret is on that line.
   */
  edge: 'close' | 'line' | 'open';
  /** Pairs the open and close markers of one span. Line markers use -1. */
  span: number;
  /** Overrides the kind of line for a line marker, such as a quote inside a list. */
  line?: MarkdownLineKind;
}

export interface MarkdownSegment {
  /** Lexical text format flags, such as `IS_BOLD`. */
  format: number;
  text: string;
  marker?: MarkdownMarker;
}

export interface MarkdownLine {
  kind: MarkdownLineKind;
  segments: MarkdownSegment[];
  /** The rendered number of an ordered list item. */
  number?: number;
}

const LINE_MARKER: MarkdownMarker = {edge: 'line', span: -1};
const QUOTE_MARKER: MarkdownMarker = {edge: 'line', line: 'quote', span: -1};
const RULE_MARKER: MarkdownMarker = {edge: 'line', line: 'rule', span: -1};
const SPAN_FORMATS: Partial<Record<string, number>> = {
  del: IS_STRIKETHROUGH,
  em: IS_ITALIC,
  link: IS_UNDERLINE,
  strong: IS_BOLD,
};
const LIST_MARKER = /^[ \t]*(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)/;

function childTokens(token: Token): Token[] {
  const nested = token as {items?: Token[]; tokens?: Token[]};
  return nested.items ?? nested.tokens ?? [];
}

/**
 * Parses each line of the editor text into formatted segments and syntax
 * markers, using the same lexer that renders the sent message.
 *
 * Marked does not report offsets, so each token is located from where the
 * previous one ended, inside its parent's source. Containers whose source marked
 * rewrites, such as a blockquote without its `>` prefixes, cannot be located;
 * their children are then searched in the parent's source instead.
 */
export function parseMarkdownLines(lines: readonly string[]): MarkdownLine[] {
  const text = lines.join('\n');
  const starts = lineStarts(lines);
  const formats = Array.from({length: text.length}, () => 0);
  const markers: Array<MarkdownMarker | undefined> = [];
  const kinds = lines.map((): MarkdownLineKind => 'text');
  const numbers = new Map<number, number>();
  let nextSpan = 0;

  const lineOf = (offset: number) => {
    let line = 0;
    while (line + 1 < starts.length && (starts[line + 1] ?? Infinity) <= offset) {
      line++;
    }
    return line;
  };
  const lineEnd = (line: number) => (starts[line + 1] ?? text.length + 1) - 1;
  const mark = (start: number, end: number, marker: MarkdownMarker) => {
    for (let at = start; at < end; at++) {
      markers[at] ??= marker;
    }
  };
  const format = (start: number, end: number, flag: number) => {
    for (let at = start; at < end; at++) {
      formats[at] = (formats[at] ?? 0) | flag;
    }
  };
  const locate = (raw: string, from: number, to: number) => {
    const at = text.indexOf(raw, from);
    return at === -1 || at + raw.length > to ? -1 : at;
  };

  const span = (token: Token, start: number, end: number, innerStart: number) => {
    const inner = (token as {text?: string}).text ?? '';
    const innerEnd = innerStart + inner.length;
    if (
      innerStart <= start ||
      innerEnd > end ||
      text.slice(innerStart, innerEnd) !== inner
    ) {
      return;
    }
    const id = nextSpan++;
    mark(start, innerStart, {edge: 'open', span: id});
    mark(innerEnd, end, {edge: 'close', span: id});
    format(start, end, SPAN_FORMATS[token.type] ?? 0);
    walk(childTokens(token), innerStart, innerEnd);
  };

  // Marked trims a list's trailing whitespace, such as an empty last item's
  // space, so items are located one by one.
  const visitList = (token: Token, start: number, end: number) => {
    const list = token as {items: Token[]; ordered: boolean; start: number | ''};
    let cursor = start;
    for (const [index, item] of list.items.entries()) {
      const at = locate(item.raw, cursor, end);
      if (at === -1) {
        walk(childTokens(item), cursor, end);
        continue;
      }
      const itemEnd = at + item.raw.length;
      const line = lineOf(at);
      const markerLength = text.slice(at, lineEnd(line)).match(LIST_MARKER)?.[0].length;
      if (markerLength) {
        mark(at, at + markerLength, LINE_MARKER);
        kinds[line] = list.ordered ? 'ordered' : 'bullet';
        if (list.ordered) {
          numbers.set(line, (list.start === '' ? 1 : list.start) + index);
        }
      }
      walk(childTokens(item), at, itemEnd);
      cursor = itemEnd;
    }
  };

  const visit = (token: Token, start: number, end: number) => {
    const firstLine = lineOf(start);
    // A block's source includes its trailing newline, which belongs to no line.
    const lastLine = lineOf(Math.max(start, end - 1));

    switch (token.type) {
      case 'strong':
      case 'em':
      case 'del': {
        const inner = (token as {text?: string}).text ?? '';
        const open = text.slice(start, end).indexOf(inner, 1);
        span(token, start, end, open === -1 ? -1 : start + open);
        return;
      }
      case 'link':
        if (text[start] === '[') {
          span(token, start, end, start + 1);
        }
        return;
      case 'codespan': {
        let fence = 0;
        while (text[start + fence] === '`') {
          fence++;
        }
        const id = nextSpan++;
        mark(start, start + fence, {edge: 'open', span: id});
        mark(end - fence, end, {edge: 'close', span: id});
        format(start + fence, end - fence, IS_CODE);
        return;
      }
      case 'code': {
        const lead = text.slice(start).match(/^[ \t>]*/)?.[0].length ?? 0;
        const fence = text[start + lead];
        const fenced = fence === '`' || fence === '~';
        let length = 0;
        while (fenced && text[start + lead + length] === fence) {
          length++;
        }
        for (let line = firstLine; line <= lastLine; line++) {
          const isFence =
            fenced &&
            (line === firstLine ||
              (line === lastLine && closesFence(lines[line] ?? '', fence, length)));
          const lineStart = starts[line] ?? start;
          const from = line === firstLine ? start : lineStart;
          const to = Math.min(lineEnd(line), end);
          kinds[line] = isFence ? 'fence' : 'code';
          if (isFence) {
            mark(lineStart, to, LINE_MARKER);
          } else {
            format(from, to, IS_CODE);
          }
        }
        return;
      }
      case 'blockquote':
        for (let line = firstLine; line <= lastLine; line++) {
          const from = line === firstLine ? start : (starts[line] ?? start);
          const to = quoteMarkerEnd(text, from);
          if (to > from) {
            mark(from, to, QUOTE_MARKER);
            if (kinds[line] === 'text') {
              kinds[line] = 'quote';
            }
          }
        }
        walk(childTokens(token), start, end);
        return;
      case 'list':
        visitList(token, start, end);
        return;
      case 'hr':
        mark(start, lineEnd(firstLine), RULE_MARKER);
        if (kinds[firstLine] === 'text' || kinds[firstLine] === 'quote') {
          kinds[firstLine] = 'rule';
        }
        return;
      default:
        walk(childTokens(token), start, end);
    }
  };

  function walk(tokens: Token[], from: number, to: number) {
    let cursor = from;
    for (const token of tokens) {
      const raw = (token as {raw?: string}).raw;
      if (!raw) {
        continue;
      }
      const start = locate(raw, cursor, to);
      if (start === -1) {
        if (token.type === 'list') {
          visitList(token, cursor, to);
        } else {
          walk(childTokens(token), cursor, to);
        }
        continue;
      }
      visit(token, start, start + raw.length);
      cursor = start + raw.length;
    }
  }

  walk(MarkedLexer.lex(text), 0, text.length);

  return lines.map((line, index) => {
    const parsed: MarkdownLine = {
      kind: kinds[index] ?? 'text',
      segments: lineSegments(line, starts[index] ?? 0, formats, markers),
    };
    const number = numbers.get(index);
    if (number !== undefined) {
      parsed.number = number;
    }
    return parsed;
  });
}

function quoteMarkerEnd(text: string, from: number): number {
  let at = from;
  while (text[at] === ' ' || text[at] === '\t') {
    at++;
  }
  if (text[at] !== '>') {
    return from;
  }
  while (text[at] === '>') {
    at++;
    if (text[at] === ' ' || text[at] === '\t') {
      at++;
    }
  }
  return at;
}

function closesFence(line: string, fence: string, length: number): boolean {
  const trimmed = line.replace(/^[ \t>]*/, '').trimEnd();
  return trimmed.length >= length && [...trimmed].every(char => char === fence);
}

function lineSegments(
  line: string,
  start: number,
  formats: readonly number[],
  markers: ReadonlyArray<MarkdownMarker | undefined>
): MarkdownSegment[] {
  const segments: MarkdownSegment[] = [];
  for (let at = 0; at < line.length; at++) {
    const char = line.charAt(at);
    const marker = markers[start + at];
    // Markers keep weight and slant, but never look like code or a link.
    const flags = formats[start + at] ?? 0;
    const format = marker ? flags & ~(IS_CODE | IS_UNDERLINE) : flags;
    const previous = segments.at(-1);
    if (previous?.format === format && previous.marker === marker) {
      previous.text += char;
      continue;
    }
    segments.push(marker ? {format, marker, text: char} : {format, text: char});
  }
  return segments;
}

function lineStarts(lines: readonly string[]): number[] {
  let offset = 0;
  return lines.map(line => {
    const start = offset;
    offset += line.length + 1;
    return start;
  });
}
