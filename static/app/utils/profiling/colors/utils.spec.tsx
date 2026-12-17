import {ThemeFixture} from 'sentry-fixture/theme';

import {CallTreeNode} from 'sentry/utils/profiling/callTreeNode';
import {makeLightFlamegraphTheme} from 'sentry/utils/profiling/flamegraph/flamegraphTheme';
import type {FlamegraphFrame} from 'sentry/utils/profiling/flamegraphFrame';
import {Frame} from 'sentry/utils/profiling/frame';

import {
  makeColorBufferForNodes,
  makeColorMapByLibrary,
  makeColorMapByRecursion,
  makeColorMapBySymbolName,
  makeStackToColor,
} from './utils';

const theme = makeLightFlamegraphTheme(ThemeFixture());

const f = (key: number, name: string, file?: string, image?: string): FlamegraphFrame => {
  return {
    frame: new Frame({key: name + (file ? file : ''), name, file, image}),
    children: [],
    parent: null,
    start: 0,
    end: 0,
    key,
    depth: 0,
    node: new CallTreeNode(
      new Frame({key: name + (file ? file : ''), name, file, image}),
      null
    ),
  };
};

const getDominantColor = (
  c: [number, number, number] | [number, number, number, number] | undefined
): string => {
  if (!c) {
    throw new Error('Color not found');
  }

  const index = c.indexOf(Math.max(...c.slice(0, 3)));
  return index === 0 ? 'red' : index === 1 ? 'green' : 'blue';
};

describe('makeStackToColor', () => {
  it('uses fallback color in case frames is not found', () => {
    // Bright red color fallback
    const fallback = [1, 0, 0, 1] as [number, number, number, number];

    const makeFn = makeStackToColor(fallback);

    const frames = [f(0, 'a')];

    const {colorBuffer} = makeFn(
      frames,
      () => new Map(),
      theme.COLORS.COLOR_BUCKET,
      theme
    );
    expect(colorBuffer.slice(0, 4)).toEqual(fallback);
    expect(colorBuffer).toHaveLength(24);
  });

  it('uses the color encoding', () => {
    // Bright red color fallback
    const fallback = [1, 0, 0, 1] as [number, number, number, number];

    const makeFn = makeStackToColor(fallback);
    const frames = [f(0, 'a')];

    const {colorBuffer} = makeFn(
      frames,
      makeColorMapBySymbolName,
      theme.COLORS.COLOR_BUCKET,
      theme
    );
    expect(colorBuffer.slice(0, 4)).toEqual([
      1, 0.6775000000000001, 0.6775000000000001, 1,
    ]);
    expect(
      getDominantColor(colorBuffer.slice(0, 4) as [number, number, number, number])
    ).toBe('red');
    expect(colorBuffer).toHaveLength(24);
  });

  it('sets alpha component if none is set by the colorMap fn', () => {
    const makeFn = makeStackToColor([0, 0, 0, 1]);
    const frame = f(0, 'a');

    const {colorBuffer} = makeFn(
      [frame],
      () => new Map([[frame.key, [1, 0, 0]]]),
      theme.COLORS.COLOR_BUCKET,
      theme
    );
    expect(colorBuffer.slice(0, 4)).toEqual([1, 0, 0, 1]);
    expect(colorBuffer).toHaveLength(24);
  });
});

describe('makeColorBufferForNodes', () => {
  it('keeps zero alpha and fills in the missing alpha for an RGB fallback', () => {
    const frame = f(0, 'a');
    const buffer = makeColorBufferForNodes(
      [frame, f(1, 'b')],
      new Map([[frame.node, [1, 0, 0, 0]]]),
      [0, 1, 0]
    );

    expect(buffer.slice(0, 24)).toEqual(
      Array.from({length: 6}, () => [1, 0, 0, 0]).flat()
    );
    expect(buffer.slice(24)).toEqual(Array.from({length: 6}, () => [0, 1, 0, 1]).flat());
  });
});

describe('makeColorMap', () => {
  it('does not generate different colors for duplicate frames', () => {
    // Reverse order to ensure we actually sort
    const a = f(0, 'a');
    const b = f(1, 'b');

    b.frame = a.frame;

    const map = makeColorMapBySymbolName([a, b], theme.COLORS.COLOR_BUCKET);
    expect(map.get(a.key)).toEqual(map.get(b.key));
  });
  it('default colors by frame name', () => {
    // Reverse order to ensure we actually sort
    const frames = [f(1, 'c'), f(2, 'b'), f(3, 'a')];

    const map = makeColorMapBySymbolName(frames, theme.COLORS.COLOR_BUCKET);

    expect(getDominantColor(map.get(3))).toBe('red');
    expect(getDominantColor(map.get(2))).toBe('green');
    expect(getDominantColor(map.get(1))).toBe('blue');
  });

  it('colors by image', () => {
    // Reverse order to ensure we actually sort
    const frames = [
      f(1, 'c', undefined, 'c'),
      f(2, 'b', undefined, 'b'),
      f(3, 'a', undefined, 'a'),
    ];

    const map = makeColorMapByLibrary(frames, theme.COLORS.COLOR_BUCKET);

    expect(getDominantColor(map.get(3))).toBe('red');
    expect(getDominantColor(map.get(2))).toBe('green');
    expect(getDominantColor(map.get(1))).toBe('blue');
  });

  it('colors by recursive frames', () => {
    // Reverse order to ensure we actually sort
    const frames = [f(0, 'aaa'), f(1, 'aaa'), f(2, 'aaa'), f(3, 'c')];

    frames[1]!.node.recursive = frames[0]!.node;
    frames[2]!.node.recursive = frames[1]!.node;

    const map = makeColorMapByRecursion(frames, theme.COLORS.COLOR_BUCKET);

    expect(getDominantColor(map.get(1))).toBe('red');
    expect(map.get(3)).toBeUndefined();
  });
});
