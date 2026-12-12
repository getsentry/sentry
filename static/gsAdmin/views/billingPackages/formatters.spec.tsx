import {
  formatPriceCents,
  formatUnitPriceCents,
  formatVolume,
  lowestUnitPriceCents,
} from 'admin/views/billingPackages/formatters';

describe('formatUnitPriceCents', () => {
  it.each([
    ['0.03625', '$0.0003625'],
    ['24.999984', '$0.24999984'],
    ['0.0002', '$0.000002'],
    ['0.30303', '$0.0030303'],
    ['31.25', '$0.3125'],
    ['50', '$0.50'],
    ['1', '$0.01'],
    ['100', '$1.00'],
    ['4000', '$40.00'],
    ['0', '$0.00'],
    ['123456789', '$1,234,567.89'],
  ])('shows %s cents as %s, digit for digit', (cents, expected) => {
    expect(formatUnitPriceCents(cents)).toBe(expected);
  });

  it('keeps digits that float division or rounding would change', () => {
    // Number('0.3001') / 100 is 0.0030009999999999998
    expect(formatUnitPriceCents('0.3001')).toBe('$0.003001');
    // Number('0.00574') / 100 is 0.000057400000000000006
    expect(formatUnitPriceCents('0.00574')).toBe('$0.0000574');
    // More digits than displayUnitPrice's maxDigits keeps
    expect(formatUnitPriceCents('0.123456789012')).toBe('$0.00123456789012');
  });

  it('shows a value that is not a plain decimal as it came', () => {
    expect(formatUnitPriceCents('1e-7')).toBe('1e-7');
  });

  it('shows a missing price as a dash', () => {
    expect(formatUnitPriceCents(null)).toBe('–');
    expect(formatUnitPriceCents(undefined)).toBe('–');
  });
});

describe('formatPriceCents', () => {
  it('shows integer cents as dollars with cents', () => {
    expect(formatPriceCents(2900)).toBe('$29.00');
    expect(formatPriceCents(175000)).toBe('$1,750.00');
    expect(formatPriceCents(0)).toBe('$0.00');
  });

  it('shows an interval the package does not sell as a dash, not $0', () => {
    expect(formatPriceCents(undefined)).toBe('–');
  });
});

describe('formatVolume', () => {
  it('shows counts with thousands separators and no unit', () => {
    expect(formatVolume(50000, 'count')).toBe('50,000');
  });

  it('names other units', () => {
    expect(formatVolume(5, 'GB')).toBe('5 GB');
    expect(formatVolume(1, 'hour')).toBe('1 hour');
    expect(formatVolume(0, 'hour')).toBe('0 hours');
    expect(formatVolume(500, 'credit')).toBe('500 credits');
    expect(formatVolume(2.5, 'GB')).toBe('2.5 GB');
  });
});

describe('lowestUnitPriceCents', () => {
  it('returns the lowest price of any tier and interval, as sent', () => {
    expect(
      lowestUnitPriceCents([
        {start: 0, unitPriceCents: {'1': '0.3', '12': '0.3'}},
        {start: 10000, unitPriceCents: {'1': '0.27', '12': '0.27'}},
        {start: 100000, unitPriceCents: {'1': '0.243', '12': '0.2430'}},
      ])
    ).toBe('0.243');
  });

  it('returns undefined without tiers', () => {
    expect(lowestUnitPriceCents([])).toBeUndefined();
  });
});
