import {getTimestampOfEChartsData} from './getTimestampOfEChartsData';

describe('getTimestampOfEChartsData', () => {
  it('reads the timestamp of a time series point', () => {
    expect(getTimestampOfEChartsData({value: [1729796400000, 42]})).toBe(1729796400000);
    expect(getTimestampOfEChartsData({value: [1729796400000, '-']})).toBe(1729796400000);
  });

  it('has no timestamp when the value is not a tuple', () => {
    expect(getTimestampOfEChartsData({value: 42})).toBeUndefined();
    expect(getTimestampOfEChartsData(undefined)).toBeUndefined();
  });

  it('has no timestamp when the first element is not a number', () => {
    expect(getTimestampOfEChartsData({value: ['2024-10-24', 42]})).toBeUndefined();
  });
});
