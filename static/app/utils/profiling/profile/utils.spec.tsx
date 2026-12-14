import {createSentrySampleProfileFrameIndex, memoizeByReference} from './utils';

describe('createSentrySampleProfileFrameIndex', () => {
  it('dedupes frames', () => {
    const frames = [
      {in_app: true, function: 'foo', lineno: 100},
      {in_app: true, function: 'bar', lineno: 105},
      {in_app: true, function: 'foo', lineno: 100},
    ];
    const frameIndex = createSentrySampleProfileFrameIndex(frames, 'javascript');

    expect(frameIndex).toEqual({0: frameIndex[0], 1: frameIndex[1], 2: frameIndex[0]});
  });
});

describe('memoizeByReference', () => {
  it('doesnt crash w/o args', () => {
    const spy = jest.fn().mockImplementation(() => 1);
    const fn = memoizeByReference<void, number>(spy);

    expect(() => fn()).not.toThrow();
    expect(fn()).toBe(1);

    expect(spy).toHaveBeenCalledTimes(2);
  });
  it('memoizes when values match by reference', () => {
    const fn = jest.fn().mockImplementation(v => v);

    const val = Math.random();
    const memoized = memoizeByReference(fn);

    memoized(val);
    const result = memoized(val);

    expect(result).toEqual(val);
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it('re-evaluates when values do not match by reference', () => {
    const fn = jest.fn().mockImplementation(v => v);

    const memoized = memoizeByReference(fn);

    memoized(1);
    const result = memoized(2);

    expect(result).toBe(2);
    expect(fn).toHaveBeenCalledTimes(2);
  });
});
