import {
  $createTextNode,
  $getRoot,
  $getSelection,
  $isElementNode,
  $isLineBreakNode,
  $isRangeSelection,
  $isTabNode,
  $isTextNode,
  type ElementNode,
  type LexicalEditor,
  type LexicalNode,
  type PointType,
} from 'lexical';

import {
  parseMarkdownLines,
  type MarkdownLine,
  type MarkdownLineKind,
  type MarkdownSegment,
} from './markdownSyntax';
import {
  $createComposerMarkerNode,
  $isComposerMarkerNode,
  type ComposerMarkerNode,
  type MarkerInfo,
} from './markerNode';

/** Stands in for mention characters, so markdown never parses inside a mention. */
const MENTION_MASK = '\uFFFC';
const LIST_ITEM = /^((?:\s*>)*\s*)(?:([-*+])|(\d{1,9})([.)]))(?: (.*))?$/;

interface Line {
  nodes: LexicalNode[];
  start: number;
}

type SourceMap = Array<{end: number; node: LexicalNode; start: number}>;

type Planned =
  | {format: number; kind: 'text'; text: string}
  | {format: number; kind: 'marker'; marker: MarkerInfo; text: string}
  | {kind: 'kept'; node: LexicalNode};

type ListEnter = {kind: 'continue'; marker: string} | {kind: 'end'};

/**
 * What Enter does at the end of a list item: continue the list with the next
 * marker, or end it when the item is empty.
 */
export function getListEnter(line: string, rendered?: number): ListEnter | undefined {
  const match = LIST_ITEM.exec(line);
  if (!match) {
    return undefined;
  }
  const [, indent, bullet, number, delimiter, content] = match;
  if (!content?.trim()) {
    return {kind: 'end'};
  }
  const marker = bullet ?? `${(rendered ?? Number(number)) + 1}${delimiter}`;
  return {kind: 'continue', marker: `${indent}${marker} `};
}

/**
 * Splits each line into text and marker nodes that match its markdown. Lines
 * already in that shape are left alone, so the caret and history are kept.
 */
export function $styleMarkdown(): void {
  const selection = $getSelection();
  const points = $isRangeSelection(selection) ? [selection.anchor, selection.focus] : [];

  for (const paragraph of $getRoot().getChildren()) {
    if (!$isElementNode(paragraph)) {
      continue;
    }
    const map = $sourceMap(paragraph);
    const parsed = parseMarkdownLines(draftLines(map));
    const saved = points.flatMap(point => {
      const offset = $offsetOf(point, paragraph, map);
      return offset === undefined ? [] : [{point, offset}];
    });
    const lines = $lines(paragraph);
    let changed = false;
    for (let index = lines.length - 1; index >= 0; index--) {
      const line = lines[index];
      const parsedLine = parsed[index];
      const nodes = line && parsedLine ? $restyledLine(line, parsedLine) : undefined;
      if (line && nodes) {
        changed = true;
        paragraph.splice(line.start, line.nodes.length, nodes);
      }
    }
    if (changed) {
      const restyled = $sourceMap(paragraph);
      for (const {point, offset} of saved) {
        $setPointAt(point, paragraph, restyled, offset);
      }
    }
  }
}

/**
 * Handles a line break at the end of a list item or rule. Returns false when
 * the default line break applies.
 */
export function $insertMarkdownLineBreak(): boolean {
  const selection = $getSelection();
  if (!$isRangeSelection(selection) || !selection.isCollapsed()) {
    return false;
  }
  const {anchor} = selection;
  const paragraph =
    anchor.type === 'element' ? anchor.getNode() : anchor.getNode().getParent();
  if (!$isElementNode(paragraph)) {
    return false;
  }
  const map = $sourceMap(paragraph);
  const offset = $offsetOf(anchor, paragraph, map);
  if (offset === undefined) {
    return false;
  }
  const texts = draftLines(map);
  const at = lineAt(texts, offset);
  const text = texts[at.line] ?? '';
  const parsed = parseMarkdownLines(texts)[at.line];
  if (!parsed || at.offset !== text.length) {
    return false;
  }
  const {kind, number} = parsed;
  if (kind === 'rule') {
    selection.insertRawText('\n');
    return true;
  }
  const enter =
    kind === 'bullet' || kind === 'ordered' ? getListEnter(text, number) : undefined;
  if (!enter) {
    return false;
  }
  if (enter.kind === 'continue') {
    selection.insertRawText(`\n${enter.marker}`);
    return true;
  }
  const line = $lines(paragraph)[at.line];
  if (!line) {
    return false;
  }
  for (const node of line.nodes) {
    node.remove();
  }
  anchor.set(paragraph.getKey(), line.start, 'element');
  selection.focus.set(paragraph.getKey(), line.start, 'element');
  return true;
}

/**
 * Shows the markers that the selection touches and hides the rest. Runs on the
 * DOM after each update, since it depends on the selection, not the text.
 */
export function syncMarkerVisibility(editor: LexicalEditor): void {
  const root = editor.getRootElement();
  const focused = Boolean(root?.contains(root.ownerDocument.activeElement));
  editor.getEditorState().read(() => {
    const paragraphs = $getRoot().getChildren().filter($isElementNode);
    const selected = focused
      ? $selectedRanges(paragraphs)
      : new Map<string, [number, number]>();
    for (const paragraph of paragraphs) {
      const range = selected.get(paragraph.getKey());
      const map = $sourceMap(paragraph);
      const texts = draftLines(map);
      const lines = parseMarkdownLines(texts);
      const touches = ([start, end]: [number, number]) =>
        Boolean(range && range[0] <= end && range[1] >= start);
      for (const {node, span, line, lineIndex} of $markers(map, texts)) {
        const {edge, line: kind} = node.getMarker();
        const element = editor.getElementByKey(node.getKey());
        if (!element) {
          continue;
        }
        const hidden =
          edge === 'line' ? kind !== 'fence' && !touches(line) : !touches(span);
        element.toggleAttribute('data-hidden', hidden);
        const number = lines[lineIndex]?.number;
        if (edge === 'line' && number !== undefined) {
          const delimiter = node.getTextContent().trimEnd().slice(-1);
          element.dataset.number = `${number}${delimiter}`;
        }
      }
    }
  });
}

/**
 * Moves a caret that lands next to hidden span markers past them, so typing
 * extends the formatted text instead of landing inside invisible syntax.
 */
export function placeCaretOutsideHiddenMarkers(editor: LexicalEditor): void {
  const isHidden = (node: LexicalNode | null): node is ComposerMarkerNode =>
    $isComposerMarkerNode(node) &&
    node.getMarker().edge !== 'line' &&
    Boolean(editor.getElementByKey(node.getKey())?.hasAttribute('data-hidden'));

  const target = editor.getEditorState().read(() => {
    const selection = $getSelection();
    if (
      !$isRangeSelection(selection) ||
      !selection.isCollapsed() ||
      selection.anchor.type !== 'text'
    ) {
      return null;
    }
    const node = selection.anchor.getNode();
    const offset = selection.anchor.offset;
    const after =
      isHidden(node) && node.getMarker().edge === 'close'
        ? node
        : offset === node.getTextContentSize()
          ? node.getNextSibling()
          : null;
    if (isHidden(after) && after.getMarker().edge === 'close') {
      let last = after;
      for (
        let next = last.getNextSibling();
        isHidden(next);
        next = next.getNextSibling()
      ) {
        if (next.getMarker().edge !== 'close') {
          break;
        }
        last = next;
      }
      return {key: last.getKey(), offset: last.getTextContentSize()};
    }
    const before =
      isHidden(node) && node.getMarker().edge === 'open'
        ? node
        : offset === 0
          ? node.getPreviousSibling()
          : null;
    if (isHidden(before) && before.getMarker().edge === 'open') {
      let first = before;
      for (
        let previous = first.getPreviousSibling();
        isHidden(previous);
        previous = previous.getPreviousSibling()
      ) {
        if (previous.getMarker().edge !== 'open') {
          break;
        }
        first = previous;
      }
      return {key: first.getKey(), offset: 0};
    }
    return null;
  });
  if (!target) {
    return;
  }
  editor.update(() => {
    const selection = $getSelection();
    if ($isRangeSelection(selection)) {
      selection.anchor.set(target.key, target.offset, 'text');
      selection.focus.set(target.key, target.offset, 'text');
    }
  });
}

function $lines(paragraph: ElementNode): Line[] {
  let line: Line = {nodes: [], start: 0};
  const lines = [line];
  for (const [index, child] of paragraph.getChildren().entries()) {
    if ($isLineBreakNode(child)) {
      line = {nodes: [], start: index + 1};
      lines.push(line);
    } else {
      line.nodes.push(child);
    }
  }
  return lines;
}

function $sourceMap(paragraph: ElementNode): SourceMap {
  let offset = 0;
  return paragraph.getChildren().map(node => {
    const start = offset;
    offset += node.getTextContentSize();
    return {node, start, end: offset};
  });
}

function isKept(node: LexicalNode): boolean {
  return $isTabNode(node) || !$isTextNode(node);
}

function isMention(node: LexicalNode): boolean {
  return !$isTextNode(node) && !$isLineBreakNode(node);
}

function draftLines(map: SourceMap): string[] {
  return map
    .map(({node}) =>
      isMention(node)
        ? MENTION_MASK.repeat(node.getTextContentSize())
        : node.getTextContent()
    )
    .join('')
    .split('\n');
}

function $offsetOf(
  point: PointType,
  paragraph: ElementNode,
  map: SourceMap
): number | undefined {
  if (point.type === 'element') {
    if (point.key !== paragraph.getKey()) {
      return undefined;
    }
    return map[point.offset]?.start ?? map.at(-1)?.end ?? 0;
  }
  const at = map.find(({node}) => node.getKey() === point.key);
  return at ? at.start + point.offset : undefined;
}

function $setPointAt(
  point: PointType,
  paragraph: ElementNode,
  map: SourceMap,
  offset: number
): void {
  for (const [index, {node, start, end}] of map.entries()) {
    if ($isTextNode(node) && offset <= end) {
      point.set(node.getKey(), offset - start, 'text');
      return;
    }
    if (!$isTextNode(node) && offset < end) {
      point.set(paragraph.getKey(), index + (offset > start ? 1 : 0), 'element');
      return;
    }
  }
  point.set(paragraph.getKey(), map.length, 'element');
}

function lineAt(texts: string[], offset: number): {line: number; offset: number} {
  let start = 0;
  for (const [line, text] of texts.entries()) {
    if (offset <= start + text.length) {
      return {line, offset: offset - start};
    }
    start += text.length + 1;
  }
  return {line: texts.length - 1, offset: texts.at(-1)?.length ?? 0};
}

function $restyledLine(line: Line, parsed: MarkdownLine): LexicalNode[] | undefined {
  const kept = new Map<number, LexicalNode>();
  let text = '';
  for (const node of line.nodes) {
    if (isKept(node)) {
      kept.set(text.length, node);
    }
    text += node.getTextContent();
  }

  const plan: Planned[] = [];
  let offset = 0;
  let end = 0;
  for (const segment of parsed.segments) {
    end += segment.text.length;
    while (offset < end) {
      const node = kept.get(offset);
      if (node) {
        plan.push({kind: 'kept', node});
        offset += node.getTextContentSize();
        continue;
      }
      let to = offset + 1;
      while (to < end && !kept.has(to)) {
        to++;
      }
      plan.push(...plannedText(text.slice(offset, to), segment, parsed.kind));
      offset = to;
    }
  }

  const current = line.nodes.map($plannedFromNode);
  if (
    current.length === plan.length &&
    current.every((item, index) => isSamePlan(item, plan[index]))
  ) {
    return undefined;
  }
  return plan.map((item): LexicalNode => {
    switch (item.kind) {
      case 'kept':
        return item.node;
      case 'text':
        return $createTextNode(item.text).setFormat(item.format);
      case 'marker':
        return $createComposerMarkerNode(item.text, item.marker).setFormat(item.format);
    }
  });
}

function plannedText(
  text: string,
  segment: MarkdownSegment,
  line: MarkdownLineKind
): Planned[] {
  if (!segment.marker) {
    return [{kind: 'text', format: segment.format, text}];
  }
  const {line: syntax, ...marker} = segment.marker;
  return [
    {
      kind: 'marker',
      format: segment.format,
      marker: {...marker, line: syntax ?? line},
      text,
    },
  ];
}

function $plannedFromNode(node: LexicalNode): Planned {
  if (isKept(node)) {
    return {kind: 'kept', node};
  }
  if ($isComposerMarkerNode(node)) {
    return {
      kind: 'marker',
      format: node.getFormat(),
      marker: node.getMarker(),
      text: node.getTextContent(),
    };
  }
  return {
    kind: 'text',
    format: $isTextNode(node) ? node.getFormat() : 0,
    text: node.getTextContent(),
  };
}

function isSamePlan(a: Planned, b: Planned | undefined): boolean {
  if (!b) {
    return false;
  }
  if (a.kind === 'kept' || b.kind === 'kept') {
    return a.kind === 'kept' && b.kind === 'kept' && a.node.is(b.node);
  }
  if (a.kind === 'marker' && b.kind === 'marker') {
    return (
      a.text === b.text &&
      a.format === b.format &&
      a.marker.line === b.marker.line &&
      a.marker.edge === b.marker.edge &&
      a.marker.span === b.marker.span
    );
  }
  return a.kind === b.kind && a.text === b.text && a.format === b.format;
}

function $markers(
  map: SourceMap,
  texts: string[]
): Array<{
  line: [number, number];
  lineIndex: number;
  node: ComposerMarkerNode;
  span: [number, number];
}> {
  const spans = new Map<number, [number, number]>();
  const markers = map.flatMap(({node, start, end}) => {
    if (!$isComposerMarkerNode(node)) {
      return [];
    }
    const id = node.getMarker().span;
    const span = spans.get(id);
    spans.set(id, [span?.[0] ?? start, end]);
    const at = lineAt(texts, start);
    const lineStart = start - at.offset;
    const line: [number, number] = [lineStart, lineStart + (texts[at.line]?.length ?? 0)];
    return [{node, id, line, lineIndex: at.line}];
  });
  return markers.map(({id, ...marker}) => ({
    ...marker,
    span: spans.get(id) ?? marker.line,
  }));
}

function $selectedRanges(paragraphs: ElementNode[]): Map<string, [number, number]> {
  const ranges = new Map<string, [number, number]>();
  const selection = $getSelection();
  if (!$isRangeSelection(selection)) {
    return ranges;
  }
  const [a, b] = [selection.anchor, selection.focus].map(point => {
    for (const [order, paragraph] of paragraphs.entries()) {
      const offset = $offsetOf(point, paragraph, $sourceMap(paragraph));
      if (offset !== undefined) {
        return {order, offset};
      }
    }
    return null;
  });
  if (!a || !b) {
    return ranges;
  }
  const [start, end] = (a.order - b.order || a.offset - b.offset) <= 0 ? [a, b] : [b, a];
  for (let order = start.order; order <= end.order; order++) {
    const paragraph = paragraphs[order];
    if (!paragraph) {
      continue;
    }
    ranges.set(paragraph.getKey(), [
      order === start.order ? start.offset : 0,
      order === end.order ? end.offset : paragraph.getTextContentSize(),
    ]);
  }
  return ranges;
}
