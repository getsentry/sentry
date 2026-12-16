import {markLineColor} from './lowConfidenceStripes';

describe('markLineColor', () => {
  it.each([
    {mark: '#7553ff', line: '#140042'},
    {mark: '#f03a9c', line: '#560033'},
    {mark: '#f9a03f', line: '#744200'},
    {mark: '#2a9d8f', line: '#003630'},
  ])('darkens $mark to a 4:1 contrast in the same hue', ({mark, line}) => {
    expect(markLineColor(mark)).toBe(line.toUpperCase());
  });

  it('lightens marks too dark to reach a 4:1 contrast by darkening', () => {
    expect(markLineColor('#1d3557')).toBe('#7494C3');
  });
});
