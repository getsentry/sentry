import {markLineColor} from './lowConfidenceStripes';

describe('markLineColor', () => {
  it.each([
    {mark: '#7553ff', line: '#320086'},
    {mark: '#f03a9c', line: '#7a004a'},
    {mark: '#f9a03f', line: '#8e5200'},
    {mark: '#2a9d8f', line: '#004c44'},
  ])('darkens $mark to a 3:1 contrast in the same hue', ({mark, line}) => {
    expect(markLineColor(mark)).toBe(line.toUpperCase());
  });

  it('lightens marks too dark to reach a 3:1 contrast by darkening', () => {
    expect(markLineColor('#1d3557')).toBe('#5F7FAB');
  });
});
