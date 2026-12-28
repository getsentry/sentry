import {Feature} from 'sentry/components/acl/feature';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {ProjectPageFilter} from 'sentry/components/pageFilters/project/projectPageFilter';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {WorkflowEngineListLayout} from 'sentry/components/workflowEngine/layout/list';
import {t} from 'sentry/locale';
import {SessionSlosTables} from 'sentry/views/explore/sessions/sessionSlos';

import {DetectorListActions} from './common/detectorListActions';

const TITLE = t('Session SLOs');
const DESCRIPTION = t(
  'Service level objectives on healthy sessions or a health marker, per project or cohort, with their error budget and burn rates.'
);
const DOCS_URL = 'https://docs.sentry.io/product/releases/health/';

export default function SessionSlosList() {
  return (
    <Feature features="organizations:sessions-v2">
      <SentryDocumentTitle title={TITLE}>
        <WorkflowEngineListLayout
          actions={<DetectorListActions />}
          title={TITLE}
          description={DESCRIPTION}
          docsUrl={DOCS_URL}
        >
          <PageFilterBar condensed>
            <ProjectPageFilter />
          </PageFilterBar>
          <SessionSlosTables />
        </WorkflowEngineListLayout>
      </SentryDocumentTitle>
    </Feature>
  );
}
