import {getAggregateStatus} from './getAggregateStatus';
import {generateTestStats, testStatusPrecedent} from './testUtils';

describe('getAggregateStatus', () => {
  it('prioritizes errors over missed and successful check-ins', () => {
    const stats = generateTestStats([0, 1, 2, 0, 1]);
    expect(getAggregateStatus(testStatusPrecedent, stats)).toBe('error');
  });
});
