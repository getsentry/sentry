import {changeScheduleKind, parseCrontab, toCrontab} from './schedule';

describe('schedule', () => {
  it.each([
    ['15 * * * *', {kind: 'hourly', minute: 15}],
    ['0 9 * * *', {kind: 'daily', hour: 9, minute: 0}],
    ['30 9 * * 1,3', {kind: 'weekly', hour: 9, minute: 30, weekdays: [1, 3]}],
    ['0 18 15 * *', {kind: 'monthly', hour: 18, minute: 0, dayOfMonth: 15}],
    ['0 10,22 * * *', {kind: 'custom', crontab: '0 10,22 * * *'}],
    ['0 9 1 * 1', {kind: 'custom', crontab: '0 9 1 * 1'}],
    ['0 9 1 6 *', {kind: 'custom', crontab: '0 9 1 6 *'}],
  ] as const)('reads %s and writes it back', (crontab, schedule) => {
    expect(parseCrontab(crontab)).toEqual(schedule);
    expect(toCrontab(parseCrontab(crontab))).toBe(crontab);
  });

  it('reads weekday ranges and Sunday as 7', () => {
    expect(parseCrontab('0 9 * * 1-5,7')).toEqual({
      kind: 'weekly',
      hour: 9,
      minute: 0,
      weekdays: [0, 1, 2, 3, 4, 5],
    });
  });

  it('keeps the time when the kind changes', () => {
    expect(changeScheduleKind({kind: 'daily', hour: 14, minute: 30}, 'weekly')).toEqual({
      kind: 'weekly',
      hour: 14,
      minute: 30,
      weekdays: [1],
    });
  });
});
