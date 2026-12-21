import {
  $create,
  $getState,
  $setState,
  createState,
  TextNode,
  type EditorConfig,
  type LexicalNode,
} from 'lexical';

import type {MarkdownLineKind, MarkdownMarker} from './markdownSyntax';

export type MarkerInfo = Omit<MarkdownMarker, 'line'> & {line: MarkdownLineKind};

const EDGES = new Set<unknown>(['close', 'line', 'open']);
const LINE_KINDS = new Set<unknown>([
  'bullet',
  'code',
  'fence',
  'ordered',
  'quote',
  'rule',
  'text',
]);

function isMarkerInfo(value: unknown): value is MarkerInfo {
  if (typeof value !== 'object' || value === null) {
    return false;
  }
  const {edge, line, span} = value as Record<string, unknown>;
  return EDGES.has(edge) && LINE_KINDS.has(line) && typeof span === 'number';
}

const markerState = createState('marker', {
  parse: (value): MarkerInfo =>
    isMarkerInfo(value) ? value : {edge: 'line', line: 'text', span: -1},
});

/**
 * Markdown syntax, such as `**` or a list bullet, kept as editable text. Styles
 * hide it while the caret is elsewhere, so the text reads as formatted.
 */
export class ComposerMarkerNode extends TextNode {
  $config() {
    return this.config('composer-marker', {
      extends: TextNode,
      stateConfigs: [{flat: true, stateConfig: markerState}],
    });
  }

  createDOM(config: EditorConfig): HTMLElement {
    const element = super.createDOM(config);
    const marker = this.getMarker();
    element.dataset.composerMarker = marker.edge;
    element.dataset.markdownLine = marker.line;
    return element;
  }

  getMarker(): MarkerInfo {
    return $getState(this, markerState);
  }
}

export function $createComposerMarkerNode(
  text: string,
  marker: MarkerInfo
): ComposerMarkerNode {
  return $setState($create(ComposerMarkerNode).setTextContent(text), markerState, marker);
}

export function $isComposerMarkerNode(
  node: LexicalNode | null | undefined
): node is ComposerMarkerNode {
  return node instanceof ComposerMarkerNode;
}
