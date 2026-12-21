import {IS_BOLD, IS_CODE, IS_ITALIC, IS_STRIKETHROUGH, IS_UNDERLINE} from 'lexical';

import {getListEnter} from './liveMarkdown';
import {parseMarkdownLines, type MarkdownSegment} from './markdownSyntax';

function describeSegments(segments: MarkdownSegment[]) {
  return segments.map(({format, marker, text}) => [text, format, marker?.edge]);
}

describe('parseMarkdownLines', () => {
  it('marks inline spans and formats their content', () => {
    const [line] = parseMarkdownLines(['a **b** *c* ~~d~~ `e` [f](https://x.io)']);

    expect(line?.kind).toBe('text');
    expect(describeSegments(line?.segments ?? [])).toEqual([
      ['a ', 0, undefined],
      ['**', IS_BOLD, 'open'],
      ['b', IS_BOLD, undefined],
      ['**', IS_BOLD, 'close'],
      [' ', 0, undefined],
      ['*', IS_ITALIC, 'open'],
      ['c', IS_ITALIC, undefined],
      ['*', IS_ITALIC, 'close'],
      [' ', 0, undefined],
      ['~~', IS_STRIKETHROUGH, 'open'],
      ['d', IS_STRIKETHROUGH, undefined],
      ['~~', IS_STRIKETHROUGH, 'close'],
      [' ', 0, undefined],
      ['`', 0, 'open'],
      ['e', IS_CODE, undefined],
      ['`', 0, 'close'],
      [' ', 0, undefined],
      ['[', 0, 'open'],
      ['f', IS_UNDERLINE, undefined],
      ['](https://x.io)', 0, 'close'],
    ]);
  });

  it('pairs the open and close markers of each span', () => {
    const [line] = parseMarkdownLines(['**a** **b**']);
    const spans = (line?.segments ?? []).flatMap(segment =>
      segment.marker ? [segment.marker.span] : []
    );

    expect(spans).toEqual([spans[0], spans[0], spans[2], spans[2]]);
    expect(spans[0]).not.toBe(spans[2]);
  });

  it('marks list bullets and ordered numbers', () => {
    const lines = parseMarkdownLines(['- one', '- **two**', '', '3. three', '4. four']);

    expect(lines.map(line => line.kind)).toEqual([
      'bullet',
      'bullet',
      'text',
      'ordered',
      'ordered',
    ]);
    expect(lines[0]?.segments[0]).toEqual({
      format: 0,
      marker: {edge: 'line', span: -1},
      text: '- ',
    });
    expect(lines[1]?.segments[1]?.marker?.edge).toBe('open');
    expect(lines.map(line => line.number)).toEqual([
      undefined,
      undefined,
      undefined,
      3,
      4,
    ]);
  });

  it('marks quotes, rules, and fenced code', () => {
    const lines = parseMarkdownLines([
      '> quoted *text*',
      '> more',
      '',
      '---',
      '',
      '```js',
      'const a = `b`;',
      '```',
    ]);

    expect(lines.map(line => line.kind)).toEqual([
      'quote',
      'quote',
      'text',
      'rule',
      'text',
      'fence',
      'code',
      'fence',
    ]);
    expect(lines[0]?.segments[0]?.text).toBe('> ');
    expect(lines[0]?.segments.find(segment => segment.text === 'text')?.format).toBe(
      IS_ITALIC
    );
    expect(lines[6]?.segments).toEqual([{format: IS_CODE, text: 'const a = `b`;'}]);
  });

  it('leaves plain text and mention placeholders unformatted', () => {
    expect(parseMarkdownLines(['Ask \uFFFC\uFFFC about 2 * 3'])).toEqual([
      {kind: 'text', segments: [{format: 0, text: 'Ask \uFFFC\uFFFC about 2 * 3'}]},
    ]);
  });
});

describe('getListEnter', () => {
  it('continues bullets and the next number', () => {
    expect(getListEnter('- item')).toEqual({kind: 'continue', marker: '- '});
    expect(getListEnter('  2) item')).toEqual({kind: 'continue', marker: '  3) '});
    expect(getListEnter('1. item', 4)).toEqual({kind: 'continue', marker: '5. '});
  });

  it('ends a list on an empty item', () => {
    expect(getListEnter('- ')).toEqual({kind: 'end'});
    expect(getListEnter('plain')).toBeUndefined();
  });
});
