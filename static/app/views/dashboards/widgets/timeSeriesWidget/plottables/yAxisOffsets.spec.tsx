import {YAxisOffsets} from './yAxisOffsets';

function stackAll(...areas: Array<number | null>): YAxisOffsets {
  return areas.reduce(
    (offsets, value) => offsets.stack([{timestamp: 0, value}]),
    new YAxisOffsets()
  );
}

describe('YAxisOffsets', () => {
  it('starts with nothing to stack on', () => {
    expect(new YAxisOffsets().place(0, 10)).toEqual({top: 10, bottom: undefined});
  });

  it('stacks positive and negative values separately', () => {
    const offsets = stackAll(10, -5);

    expect(offsets.place(0, 3)).toEqual({top: 13, bottom: 10});
    expect(offsets.place(0, -2)).toEqual({top: -7, bottom: -5});
  });

  it('starts a value on the other side of zero from the stack at the axis', () => {
    expect(stackAll(10).place(0, -5)).toEqual({top: -5, bottom: undefined});
  });

  it('skips missing values', () => {
    expect(stackAll(10, null).place(0, 3)).toEqual({top: 13, bottom: 10});
  });

  it('stacks a zero on the nearest top of either sign', () => {
    expect(stackAll(10, -5).place(0, 0)).toEqual({top: -5, bottom: -5});
    expect(stackAll(-5, 10).place(0, 0)).toEqual({top: 10, bottom: 10});
  });

  it('stacks nothing on a top of zero', () => {
    expect(stackAll(0).place(0, 3)).toEqual({top: 3, bottom: undefined});
  });

  it('stacks each timestamp separately', () => {
    const offsets = new YAxisOffsets().stack([
      {timestamp: 0, value: 10},
      {timestamp: 100, value: 20},
    ]);

    expect(offsets.place(0, 1)).toEqual({top: 11, bottom: 10});
    expect(offsets.place(100, 1)).toEqual({top: 21, bottom: 20});
    expect(offsets.place(200, 1)).toEqual({top: 1, bottom: undefined});
  });
});
