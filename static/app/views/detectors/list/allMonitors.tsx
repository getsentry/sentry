import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {WorkflowEngineListLayout} from 'sentry/components/workflowEngine/layout/list';
import {t} from 'sentry/locale';
import {useAutoOpenSeerExplorer} from 'sentry/views/seerExplorer/hooks/useAutoOpenSeerExplorer';

import {DetectorListActions} from './common/detectorListActions';
import {DetectorListContent} from './common/detectorListContent';
import {DetectorListHeader} from './common/detectorListHeader';
import {useDetectorListQuery} from './common/useDetectorListQuery';

const TITLE = t('Monitors');
const DESCRIPTION = t(
  'Monitors are used to transform errors, performance problems, and other events into issues.'
);
const DOCS_URL = 'https://docs.sentry.io/product/new-monitors-and-alerts/monitors/';

export default function AllMonitors() {
  const detectorListQuery = useDetectorListQuery();
  useAutoOpenSeerExplorer();

  return (
    <SentryDocumentTitle title={TITLE}>
      <WorkflowEngineListLayout
        actions={<DetectorListActions />}
        title={TITLE}
        description={DESCRIPTION}
        docsUrl={DOCS_URL}
      >
        <DetectorListHeader />
        <DetectorListContent
          isError={detectorListQuery.isError}
          isLoading={detectorListQuery.isLoading}
          isSuccess={detectorListQuery.isSuccess}
          data={detectorListQuery.data}
        />
      </WorkflowEngineListLayout>
    </SentryDocumentTitle>
  );
}
