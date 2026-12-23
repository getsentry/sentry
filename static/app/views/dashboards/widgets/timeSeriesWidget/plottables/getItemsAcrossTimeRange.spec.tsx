import {getItemsAcrossTimeRange} from './getItemsAcrossTimeRange';

describe('getItemsAcrossTimeRange', () => {
  const items = [0, 100, 200, 300, 400].map(timestamp => ({timestamp, value: 1}));

  function timestampsAcross(start: number, end: number, from = items) {
    return getItemsAcrossTimeRange(from, {start, end}).map(({timestamp}) => timestamp);
  }

  it('includes the nearest item on each side of the time range', () => {
    expect(timestampsAcross(150, 250)).toEqual([100, 200, 300]);
    expect(timestampsAcross(50, 350)).toEqual([0, 100, 200, 300, 400]);
  });

  it('stops at the first and last items', () => {
    expect(timestampsAcross(0, 50)).toEqual([0, 100]);
    expect(timestampsAcross(350, 400)).toEqual([300, 400]);
  });

  it('leaves out an item on either side that has no value', () => {
    const withGap = [
      {timestamp: 0, value: 1},
      {timestamp: 100, value: null},
      {timestamp: 200, value: 1},
      {timestamp: 300, value: 1},
    ];

    expect(
      getItemsAcrossTimeRange(withGap, {start: 150, end: 250}).map(
        ({timestamp}) => timestamp
      )
    ).toEqual([200, 300]);
  });
});
