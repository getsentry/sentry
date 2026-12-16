import NewAutomationPage from './new';
import {AutomationSnapshotFrame, SNAPSHOT_TAGS} from './snapshotTestUtils';

// Under SSR a nested query container never measures itself and reports zero width.
// Let it inherit the width the snapshot frame provides instead.
jest.mock('@sentry/scraps/layout/styles', () => ({
  ...jest.requireActual('@sentry/scraps/layout/styles'),
  ContainerQueryProvider: ({children}: {children: React.ReactNode}) => children,
}));

// The markdown renderer touches `document` on import, which SSR does not have.
jest.mock('@sentry/scraps/markdown', () => ({}));
// Its imports don't load under SSR, and the first step never renders it.
jest.mock('sentry/views/detectors/components/details/metric/detect', () => ({
  MetricDetectorDetailsDetect: () => null,
}));

describe('NewAutomationPage', () => {
  it.snapshot(
    'choose-kind',
    () => (
      <AutomationSnapshotFrame width={1024}>
        <NewAutomationPage />
      </AutomationSnapshotFrame>
    ),
    {viewport: 1024, tags: SNAPSHOT_TAGS}
  );
});
