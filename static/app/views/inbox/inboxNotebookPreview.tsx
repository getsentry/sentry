import {useParams} from 'react-router';

import {Container} from '@sentry/scraps/layout';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {useOrganization} from 'sentry/utils/useOrganization';
import {InvestigationAccess} from 'sentry/views/investigations/detail/investigationAccess';
import {InvestigationPageContent} from 'sentry/views/investigations/detail/investigationPageContent';
import {useInvestigationDetail} from 'sentry/views/investigations/detail/useInvestigationDetail';
import type {InvestigationDetail} from 'sentry/views/investigations/types';
import {getInvestigationPath} from 'sentry/views/investigations/utils';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

interface InboxNotebookPreviewProps {
  investigationId: string;
}

export default function InboxNotebookPreviewRoute() {
  const {id} = useParams<'id'>();
  return id ? <InboxNotebookPreview investigationId={id} /> : null;
}

export function InboxNotebookPreview({investigationId}: InboxNotebookPreviewProps) {
  return (
    <InvestigationAccess>
      <InboxNotebookPreviewContent investigationId={investigationId} />
    </InvestigationAccess>
  );
}

function InboxNotebookInner({investigation}: {investigation: InvestigationDetail}) {
  const organization = useOrganization();
  return (
    <Container containerType="inline-size">
      <InvestigationPageContent
        investigation={investigation}
        titleTo={getInvestigationPath(organization.slug, investigation.id)}
      />
    </Container>
  );
}

const InboxNotebook = registerLLMContext('investigation', InboxNotebookInner);

function InboxNotebookPreviewContent({investigationId}: InboxNotebookPreviewProps) {
  const {data: investigation, isError, refetch} = useInvestigationDetail(investigationId);

  if (!investigation) {
    return isError ? <LoadingError onRetry={refetch} /> : <LoadingIndicator />;
  }

  return <InboxNotebook investigation={investigation} />;
}
