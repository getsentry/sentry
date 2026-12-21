import {
  UptimeComparisonType,
  UptimeOpType,
  type UptimeAndOp,
  type UptimeAssertion,
  type UptimeStatusCodeOp,
} from 'sentry/views/detectors/components/uptime/types';

import {getNormalizedUptimeAssertion, normalizeAssertion} from './field';

describe('normalizeAssertion', () => {
  it('handles NaN status code value by defaulting to 200', () => {
    const op: UptimeStatusCodeOp = {
      id: 'test-1',
      op: UptimeOpType.STATUS_CODE_CHECK,
      operator: {cmp: UptimeComparisonType.EQUALS},
      value: NaN,
    };

    expect(normalizeAssertion(op)).toEqual({
      id: 'test-1',
      op: UptimeOpType.STATUS_CODE_CHECK,
      operator: {cmp: UptimeComparisonType.EQUALS},
      value: 200,
    });
  });

  it('clamps status code values to valid HTTP range', () => {
    const tooLow: UptimeStatusCodeOp = {
      id: 'test-1',
      op: UptimeOpType.STATUS_CODE_CHECK,
      operator: {cmp: UptimeComparisonType.EQUALS},
      value: 50,
    };

    const tooHigh: UptimeStatusCodeOp = {
      id: 'test-2',
      op: UptimeOpType.STATUS_CODE_CHECK,
      operator: {cmp: UptimeComparisonType.EQUALS},
      value: 700,
    };

    expect((normalizeAssertion(tooLow) as UptimeStatusCodeOp).value).toBe(100);
    expect((normalizeAssertion(tooHigh) as UptimeStatusCodeOp).value).toBe(599);
  });

  it('preserves valid status code values', () => {
    const valid: UptimeStatusCodeOp = {
      id: 'test-1',
      op: UptimeOpType.STATUS_CODE_CHECK,
      operator: {cmp: UptimeComparisonType.EQUALS},
      value: 404,
    };

    expect((normalizeAssertion(valid) as UptimeStatusCodeOp).value).toBe(404);
  });

  it('recursively normalizes nested assertions in and/or groups', () => {
    const nested: UptimeAndOp = {
      id: 'group-1',
      op: UptimeOpType.AND,
      children: [
        {
          id: 'test-1',
          op: UptimeOpType.STATUS_CODE_CHECK,
          operator: {cmp: UptimeComparisonType.EQUALS},
          value: NaN,
        },
        {
          id: 'test-2',
          op: UptimeOpType.STATUS_CODE_CHECK,
          operator: {cmp: UptimeComparisonType.EQUALS},
          value: 800,
        },
      ],
    };

    const result = normalizeAssertion(nested) as UptimeAndOp;
    expect((result.children[0] as UptimeStatusCodeOp).value).toBe(200);
    expect((result.children[1] as UptimeStatusCodeOp).value).toBe(599);
  });
});

describe('getNormalizedUptimeAssertion', () => {
  it('returns null when there are no assertions', () => {
    expect(getNormalizedUptimeAssertion(null)).toBeNull();
    expect(
      getNormalizedUptimeAssertion({
        root: {id: 'root', op: UptimeOpType.AND, children: []},
      })
    ).toBeNull();
  });

  it('normalizes every child of the root', () => {
    const assertion: UptimeAssertion = {
      root: {
        id: 'root',
        op: UptimeOpType.AND,
        children: [
          {
            id: 'status',
            op: UptimeOpType.STATUS_CODE_CHECK,
            operator: {cmp: UptimeComparisonType.EQUALS},
            value: NaN,
          },
        ],
      },
    };

    expect(getNormalizedUptimeAssertion(assertion)).toEqual({
      root: {
        id: 'root',
        op: UptimeOpType.AND,
        children: [
          {
            id: 'status',
            op: UptimeOpType.STATUS_CODE_CHECK,
            operator: {cmp: UptimeComparisonType.EQUALS},
            value: 200,
          },
        ],
      },
    });
  });
});
