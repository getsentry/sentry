import {Stack} from '@sentry/scraps/layout';

import type {ScheduleKind} from './schedule';
import {ScheduleField, ScheduleSummary} from './scheduleField';
import {AutomationSnapshotFrame, SNAPSHOT_TAGS} from './snapshotTestUtils';

const CRONTABS: Record<ScheduleKind, string> = {
  hourly: '30 * * * *',
  daily: '0 9 * * *',
  weekly: '30 9 * * 1,3,5',
  monthly: '0 18 31 * *',
  custom: '0 10,22 * * 1-5',
};

describe('ScheduleField', () => {
  it.snapshot.each<ScheduleKind>(['hourly', 'daily', 'weekly', 'monthly', 'custom'])(
    '%s',
    kind => (
      <AutomationSnapshotFrame width={480}>
        <Stack gap="md">
          <ScheduleField value={CRONTABS[kind]} onChange={() => {}} />
          <ScheduleSummary crontab={CRONTABS[kind]} />
        </Stack>
      </AutomationSnapshotFrame>
    ),
    () => ({viewport: 480, tags: SNAPSHOT_TAGS})
  );
});
