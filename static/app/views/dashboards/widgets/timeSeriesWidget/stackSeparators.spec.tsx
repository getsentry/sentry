import {areaSeparatorsSeries, barSeparatorsSeries} from './stackSeparators';

describe('barSeparatorsSeries', () => {
  it('separates segments that sit on another segment', () => {
    const [series] = barSeparatorsSeries(
      [
        {
          yAxisIndex: 0,
          layers: [
            [
              {timestamp: 1, value: 10},
              {timestamp: 2, value: 0},
            ],
            [
              {timestamp: 1, value: 5},
              {timestamp: 2, value: 5},
            ],
          ],
        },
      ],
      '#ffffff'
    );

    expect(series).toEqual(
      expect.objectContaining({data: [[1]], yAxisIndex: 0, z: 2, silent: true})
    );
  });

  it('draws nothing for bars that do not stack', () => {
    expect(
      barSeparatorsSeries(
        [
          {yAxisIndex: 0, layers: [[{timestamp: 1, value: 10}]]},
          {yAxisIndex: 0, layers: [[{timestamp: 1, value: 5}]]},
        ],
        '#ffffff'
      )
    ).toEqual([]);
  });
});

describe('areaSeparatorsSeries', () => {
  it('runs along the floor of each layer where a layer is under it', () => {
    const [series] = areaSeparatorsSeries(
      [
        {
          floor: new Map(),
          values: [
            {timestamp: 1, value: 10},
            {timestamp: 2, value: 0},
            {timestamp: 3, value: 0},
          ],
        },
        {
          floor: new Map([
            [1, 10],
            [2, 0],
            [3, 0],
          ]),
          values: [
            {timestamp: 1, value: 5},
            {timestamp: 2, value: 5},
            {timestamp: 3, value: 5},
          ],
        },
      ],
      new Map([
        [1, 15],
        [2, 5],
        [3, 5],
      ]),
      0,
      '#ffffff'
    );

    expect(series).toEqual(
      expect.objectContaining({data: [[1, 2]], encode: {x: [0, 1]}, z: 3})
    );
  });

  it('draws nothing for a single layer', () => {
    expect(
      areaSeparatorsSeries(
        [{floor: new Map(), values: [{timestamp: 1, value: 10}]}],
        new Map([[1, 10]]),
        0,
        '#ffffff'
      )
    ).toEqual([]);
  });
});
