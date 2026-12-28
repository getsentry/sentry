import {Feature} from 'sentry/components/acl/feature';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {WorkflowEngineListLayout} from 'sentry/components/workflowEngine/layout/list';
import {t} from 'sentry/locale';

import {DetectorListActions} from './common/detectorListActions';
import {DetectorListContent} from './common/detectorListContent';
import {DetectorListHeader} from './common/detectorListHeader';
import {useDetectorListQuery} from './common/useDetectorListQuery';

const TITLE = t('Session Health Monitors');
const DESCRIPTION = t(
  'Alerts on health markers, healthy and crash-free sessions, and session-based SLOs, per project or cohort.'
);

const DOCS_URL = 'https://docs.sentry.io/product/releases/health/';

export default function SessionHealthDetectorsList() {
  const detectorListQuery = useDetectorListQuery({detectorFilter: 'session_health'});

  return (
    <Feature features="organizations:sessions-v2">
      <SentryDocumentTitle title={TITLE}>
        <WorkflowEngineListLayout
          actions={<DetectorListActions />}
          title={TITLE}
          description={DESCRIPTION}
          docsUrl={DOCS_URL}
        >
          <DetectorListHeader detectorType="session_health" showTypeFilter={false} />
          <DetectorListContent
            isError={detectorListQuery.isError}
            isLoading={detectorListQuery.isLoading}
            isSuccess={detectorListQuery.isSuccess}
            data={detectorListQuery.data}
          />
        </WorkflowEngineListLayout>
      </SentryDocumentTitle>
    </Feature>
  );
}
