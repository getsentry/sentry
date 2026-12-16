import {lowConfidenceLineColor, markLineColor} from './lowConfidenceStripes';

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

describe('lowConfidenceLineColor', () => {
  it.each([
    {line: '#7553ff', text: '#302e36', stretch: '#5649aa'},
    {line: '#f03a9c', text: '#302e36', stretch: '#a23c6e'},
    {line: '#f9a03f', text: '#302e36', stretch: '#a5703b'},
  ])(
    'darkens $line toward a dark text color in the same hue',
    ({line, text, stretch}) => {
      expect(lowConfidenceLineColor(line, text)).toBe(stretch.toUpperCase());
    }
  );

  it.each([
    {line: '#7553ff', text: '#e7e5ea', stretch: '#9c95fc'},
    {line: '#f03a9c', text: '#e7e5ea', stretch: '#f589b9'},
    {line: '#f9a03f', text: '#e7e5ea', stretch: '#f5bd89'},
  ])(
    'lightens $line toward a light text color in the same hue',
    ({line, text, stretch}) => {
      expect(lowConfidenceLineColor(line, text)).toBe(stretch.toUpperCase());
    }
  );
});
