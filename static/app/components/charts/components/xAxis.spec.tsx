import {ThemeFixture} from 'sentry-fixture/theme';
import {UserFixture} from 'sentry-fixture/user';

import {ConfigStore} from 'sentry/stores/configStore';

import type {XAxisProps} from './xAxis';
import {createXAxisOptions} from './xAxis';

const theme = ThemeFixture();

function getTimeAxisLabelFormatter(axis: ReturnType<typeof createXAxisOptions>) {
  const formatter = axis.type === 'time' ? axis.axisLabel?.formatter : undefined;
  if (typeof formatter !== 'function') {
    throw new Error('Expected a time axis with a label formatter');
  }
  return (value: number, index: number) =>
    formatter(value, index, {
      time: {level: 0, lowerTimeUnit: 'minute', upperTimeUnit: 'minute'},
      level: 0,
    });
}

describe('Chart XAxis', () => {
  beforeEach(() => {
    const user = UserFixture();
    user.options.timezone = 'America/Los_Angeles';
    ConfigStore.set('user', user);
  });
  let axisLabelFormatter: (value: number, index: number) => string;
  let xAxisObj!: ReturnType<typeof createXAxisOptions>;
  const props: XAxisProps = {isGroupedByDate: true, theme};
  const timestamp = 1531094400000;

  describe('axisLabel', () => {
    describe('With Period > 24h', () => {
      describe('Local timezone', () => {
        beforeEach(() => {
          xAxisObj = createXAxisOptions({...props, period: '7d', utc: false});

          axisLabelFormatter = getTimeAxisLabelFormatter(xAxisObj);
        });

        it('formats axis label for first data point', () => {
          expect(axisLabelFormatter(timestamp, 0)).toBe('Jul 8 5:00 PM');
        });

        it('formats axis label for second data point', () => {
          expect(axisLabelFormatter(timestamp, 1)).toBe('Jul 8 5:00 PM');
        });
      });

      describe('UTC', () => {
        beforeEach(() => {
          xAxisObj = createXAxisOptions({...props, period: '7d', utc: true});

          axisLabelFormatter = getTimeAxisLabelFormatter(xAxisObj);
        });

        it('formats axis label for first data point', () => {
          expect(axisLabelFormatter(timestamp, 0)).toBe('Jul 9 12:00 AM');
        });

        it('formats axis label for second data point', () => {
          expect(axisLabelFormatter(timestamp, 1)).toBe('Jul 9 12:00 AM');
        });
      });

      describe('Multiline', () => {
        beforeEach(() => {
          xAxisObj = createXAxisOptions({...props, useMultilineDate: true, period: '7d'});

          axisLabelFormatter = getTimeAxisLabelFormatter(xAxisObj);
        });

        it('formats axis label for first data point', () => {
          expect(axisLabelFormatter(timestamp, 0)).toBe('Jul 8\n5:00 PM');
        });

        it('formats axis label for second data point', () => {
          expect(axisLabelFormatter(timestamp, 1)).toBe('Jul 8\n5:00 PM');
        });
      });
    });

    describe('With Period <= 24h', () => {
      describe('Local timezone', () => {
        beforeEach(() => {
          xAxisObj = createXAxisOptions({...props, period: '24h', utc: false});

          axisLabelFormatter = getTimeAxisLabelFormatter(xAxisObj);
        });

        it('formats axis label for first data point', () => {
          expect(axisLabelFormatter(timestamp, 0)).toBe('Jul 8 5:00 PM');
        });

        it('formats axis label for second data point', () => {
          expect(axisLabelFormatter(timestamp, 1)).toBe('5:00 PM');
        });
      });

      describe('UTC', () => {
        beforeEach(() => {
          xAxisObj = createXAxisOptions({...props, period: '24h', utc: true});

          axisLabelFormatter = getTimeAxisLabelFormatter(xAxisObj);
        });

        it('formats axis label for first data point', () => {
          expect(axisLabelFormatter(timestamp, 0)).toBe('Jul 9 12:00 AM');
        });

        it('formats axis label for second data point', () => {
          expect(axisLabelFormatter(timestamp, 1)).toBe('12:00 AM');
        });
      });

      describe('Multiline', () => {
        beforeEach(() => {
          xAxisObj = createXAxisOptions({
            ...props,
            useMultilineDate: true,
            period: '24h',
            utc: true,
          });

          axisLabelFormatter = getTimeAxisLabelFormatter(xAxisObj);
        });

        it('formats axis label for first data point', () => {
          expect(axisLabelFormatter(timestamp, 0)).toBe('Jul 9\n12:00 AM');
        });

        it('formats axis label for second data point', () => {
          expect(axisLabelFormatter(timestamp, 1)).toBe('12:00 AM');
        });
      });
    });
  });
});
