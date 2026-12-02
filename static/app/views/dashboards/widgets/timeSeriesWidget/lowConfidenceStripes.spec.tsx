import {markStripeColor} from './lowConfidenceStripes';

describe('markStripeColor', () => {
  it.each([
    {mark: '#7553ff', background: '#ffffff', stripe: '#b7a6ff'},
    {mark: '#f9a03f', background: '#ffffff', stripe: '#fcce9b'},
    {mark: '#7553ff', background: '#2e2936', stripe: '#5138b8'},
    {mark: '#f9a03f', background: '#2e2936', stripe: '#ad6c2e'},
  ])(
    'blends $background over $mark as a hard light at partial strength',
    ({mark, background, stripe}) => {
      expect(markStripeColor(mark, background)).toBe(stripe.toUpperCase());
    }
  );
});
