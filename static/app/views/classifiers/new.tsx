import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {TopBar} from 'sentry/views/navigation/topBar';

import {ConversationClassifierWizard} from './components/conversationClassifierWizard';
import {getClassifiersPath} from './utils';

const DEFAULT_SELECTION = {datetime: {period: '7d', start: null, end: null, utc: null}};

export default function NewClassifier() {
  const organization = useOrganization();

  return (
    <SentryDocumentTitle
      title={t('Create a conversation classifier')}
      orgSlug={organization.slug}
    >
      <TopBar.Slot
        name="breadcrumbs"
        title={{type: 'page-title', label: t('Create a conversation classifier')}}
        items={[
          {
            type: 'link',
            label: t('Classifiers'),
            to: getClassifiersPath(organization.slug),
          },
        ]}
      />
      <PageFiltersContainer
        disablePersistence
        skipLoadLastUsed
        defaultSelection={DEFAULT_SELECTION}
      >
        <ConversationClassifierWizard />
      </PageFiltersContainer>
    </SentryDocumentTitle>
  );
}
