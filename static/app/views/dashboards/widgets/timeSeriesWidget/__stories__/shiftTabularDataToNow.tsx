import {isValidDate} from 'sentry/utils/date/isValidDate';
import {tabularValueToDate} from 'sentry/views/dashboards/widgets/common/tabularValueToDate';
import type {TabularData} from 'sentry/views/dashboards/widgets/common/types';

export function shiftTabularDataToNow(tabularData: TabularData): TabularData {
  const currentTimestamp = Date.now();

  const lastTimestampValue = tabularData.data.at(-1)?.timestamp;
  const lastDatumDate = tabularValueToDate(lastTimestampValue);
  if (!isValidDate(lastDatumDate)) {
    return tabularData;
  }

  const diff = currentTimestamp - lastDatumDate.getTime();

  if (diff === 0) {
    return tabularData;
  }

  return {
    ...tabularData,
    data: tabularData.data.map(datum => {
      const timestampValue = datum.timestamp;
      const timestampDate = tabularValueToDate(timestampValue);
      if (!isValidDate(timestampDate)) {
        return datum;
      }

      return {
        ...datum,
        timestamp: new Date(timestampDate.getTime() + diff).toISOString(),
      };
    }),
  };
}
