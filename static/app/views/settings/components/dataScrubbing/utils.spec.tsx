import {AllowedDataScrubbingDatasets} from './types';
import {parseRuleSource, serializeRuleSource} from './utils';

describe('data scrubbing rule sources', () => {
  it.each([
    '$logentry',
    '$logentry.formatted',
    '$logentry.params',
    '$message',
    "$log.attributes.'user.email'.value || $log.body",
    "$trace_metric.attributes.'$span.attributes.'url.full'.value'.value",
  ])('keeps %s in the source editor', source => {
    expect(parseRuleSource(source)).toEqual({
      dataset: AllowedDataScrubbingDatasets.DEFAULT,
      source,
    });
    expect(serializeRuleSource(AllowedDataScrubbingDatasets.DEFAULT, source)).toBe(
      source
    );
  });

  it.each([
    ['$log.body', AllowedDataScrubbingDatasets.LOGS, 'message'],
    [
      "$log.attributes.'user.email'.value",
      AllowedDataScrubbingDatasets.LOGS,
      'user.email',
    ],
    ["$trace_metric.attributes.'foo'.value", AllowedDataScrubbingDatasets.METRICS, 'foo'],
    ["$log.attributes.'it''s'.value", AllowedDataScrubbingDatasets.LOGS, "it's"],
    [
      "$trace_metric.attributes.'**.''e-mail'''.value",
      AllowedDataScrubbingDatasets.METRICS,
      "**.'e-mail'",
    ],
  ])('round trips %s through the attribute picker', (selector, dataset, field) => {
    const parsed = parseRuleSource(selector);
    expect(parsed).toEqual({dataset, source: field});
    expect(serializeRuleSource(parsed.dataset, parsed.source)).toBe(selector);
  });
});
