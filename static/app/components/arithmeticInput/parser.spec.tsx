import {Operation, parseArithmetic} from './parser';

function operation({
  lhs,
  ...options
}: {
  lhs: Operation['lhs'];
  operator: Operation['operator'];
  rhs: Operation['rhs'];
}) {
  const result = new Operation(options);
  result.lhs = lhs;
  return result;
}

describe('arithmeticInput/parser', () => {
  it('errors on too many operators', () => {
    expect(parseArithmetic('1+1+1+1+1+1+1+1+1+1+1+1').error).toBe(
      'Maximum operators exceeded'
    );
  });

  it('errors on divide by 0', () => {
    expect(parseArithmetic('1/0').error).toBe('Division by 0 is not allowed');
  });

  it('handles one term', () => {
    expect(parseArithmetic('1').result).toBe('1');
  });

  it('handles some addition', () => {
    expect(parseArithmetic('1 + 2').result).toStrictEqual(
      operation({operator: 'plus', lhs: '1', rhs: '2'})
    );
  });

  it('handles three term addition', () => {
    expect(parseArithmetic('1 + 2 + 3').result).toStrictEqual(
      operation({
        operator: 'plus',
        lhs: operation({operator: 'plus', lhs: '1', rhs: '2'}),
        rhs: '3',
      })
    );
  });

  it('handles some multiplication', () => {
    expect(parseArithmetic('1 * 2').result).toStrictEqual(
      operation({operator: 'multiply', lhs: '1', rhs: '2'})
    );
  });

  it('handles three term multiplication', () => {
    expect(parseArithmetic('1 * 2 * 3').result).toStrictEqual(
      operation({
        operator: 'multiply',
        lhs: operation({operator: 'multiply', lhs: '1', rhs: '2'}),
        rhs: '3',
      })
    );
  });

  it('handles brackets', () => {
    expect(parseArithmetic('1 * (2 + 3)').result).toStrictEqual(
      operation({
        operator: 'multiply',
        lhs: '1',
        rhs: operation({operator: 'plus', lhs: '2', rhs: '3'}),
      })
    );

    expect(parseArithmetic('(1 + 2) / 3').result).toStrictEqual(
      operation({
        operator: 'divide',
        lhs: operation({operator: 'plus', lhs: '1', rhs: '2'}),
        rhs: '3',
      })
    );
  });

  it('handles order of operations', () => {
    expect(parseArithmetic('1 + 2 * 3').result).toStrictEqual(
      operation({
        operator: 'plus',
        lhs: '1',
        rhs: operation({operator: 'multiply', lhs: '2', rhs: '3'}),
      })
    );

    expect(parseArithmetic('1 / 2 - 3').result).toStrictEqual(
      operation({
        operator: 'minus',
        lhs: operation({operator: 'divide', lhs: '1', rhs: '2'}),
        rhs: '3',
      })
    );
  });

  it('handles fields and functions', () => {
    expect(parseArithmetic('spans.db + measurements.lcp').result).toStrictEqual(
      operation({operator: 'plus', lhs: 'spans.db', rhs: 'measurements.lcp'})
    );

    expect(parseArithmetic('failure_count() + count_unique(user)').result).toStrictEqual(
      operation({operator: 'plus', lhs: 'failure_count()', rhs: 'count_unique(user)'})
    );
  });
});
