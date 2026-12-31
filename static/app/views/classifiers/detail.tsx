import {Fragment} from 'react';
import styled from '@emotion/styled';
import moment from 'moment-timezone';

import {UserAvatar} from '@sentry/scraps/avatar';
import {DateTime} from '@sentry/scraps/dateTime';
import {DescriptionList} from '@sentry/scraps/descriptionList';
import {EmptyState} from '@sentry/scraps/emptyState';
import {InfoText} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import * as Layout from 'sentry/components/layouts/thirds';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {DatePageFilter} from 'sentry/components/pageFilters/date/datePageFilter';
import {EnvironmentPageFilter} from 'sentry/components/pageFilters/environment/environmentPageFilter';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tn} from 'sentry/locale';
import {userDisplayName} from 'sentry/utils/formatters';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';
import {ConversationsTable} from 'sentry/views/explore/conversations/components/conversationsTable';
import {useConversations} from 'sentry/views/explore/conversations/hooks/useConversations';
import {TableUrlParams} from 'sentry/views/insights/pages/agents/utils/urlParams';
import {TopBar} from 'sentry/views/navigation/topBar';

import {ClassifierFilters} from './components/classifierFilters';
import {ClassifierInstancesChart} from './components/classifierInstancesChart';
import {ClassifierMonitors} from './components/classifierMonitors';
import {ClassifierResultFilterSelect} from './components/classifierResultFilterSelect';
import {
  ClassifierDisabledAlert,
  ClassifierStatusToggle,
} from './components/classifierStatus';
import {ConversationSearch} from './components/conversationSearch';
import {DeleteClassifierButton} from './components/deleteClassifierButton';
import {ResultAttributeName} from './components/resultAttributeName';
import {useCanEditClassifier} from './hooks/useCanEditClassifier';
import {useClassifier, useUpdateClassifier} from './hooks/useClassifier';
import {useClassifierListStats} from './hooks/useClassifierListStats';
import {useClassifierOutput} from './hooks/useClassifierOutput';
import {useClassifierPageFilters} from './hooks/useClassifierPageFilters';
import {MATCHES} from './output/binary';
import {
  ALL_RESULTS,
  CLASSIFIER_DETAIL_DEFAULT_SELECTION,
  CLASSIFIER_MAX_PICKABLE_DAYS,
} from './constants';
import type {TelemetryClassifier} from './types';
import {
  getClassifiersPath,
  filterQueryHasEnvironment,
  getClassifierFilterParts,
  getDatasetLabel,
  getOutputTypeLabel,
  getResultAttributeKey,
} from './utils';

// Longer than the results' staleTime, so they are refetched once the wait is over.
const POLL_INTERVAL_MS = 90_000;

const RESET_PARAMS_ON_CHANGE = [TableUrlParams.CURSOR];

const DetailsList = styled(DescriptionList)`
  margin: 0 -${p => p.theme.space.md};
`;

function OverflowValue({value}: {value: string}) {
  return (
    <InfoText title={value} mode="overflowOnly" variant="inherit">
      {value}
    </InfoText>
  );
}

function ClassifierDetails({classifier}: {classifier: TelemetryClassifier}) {
  const project = useProjectFromId({project_id: classifier.projectId});
  const {environments, agents} = getClassifierFilterParts(classifier.filterQuery);
  const description =
    classifier.prebuiltClassifierDescription ?? classifier.naturalLanguagePrompt;

  return (
    <Stack as="section" gap="md">
      <Heading as="h3" size="md">
        {t('Details')}
      </Heading>
      {description && (
        <Text
          variant="muted"
          density="comfortable"
          wrap="pre-wrap"
          wordBreak="break-word"
          trim={false}
        >
          {description}
        </Text>
      )}
      <DetailsList striped columns="min-content auto">
        <DescriptionList.Term>{t('Type')}</DescriptionList.Term>
        <DescriptionList.Details>
          <OverflowValue value={classifier.prebuiltClassifierName ?? t('Custom')} />
        </DescriptionList.Details>
        <DescriptionList.Term>{t('Dataset')}</DescriptionList.Term>
        <DescriptionList.Details>
          {getDatasetLabel(classifier.dataset)}
        </DescriptionList.Details>
        {project && (
          <Fragment>
            <DescriptionList.Term>{t('Project')}</DescriptionList.Term>
            <DescriptionList.Details>
              <Flex justify="end" align="center" minHeight="1lh">
                <ProjectBadge project={project} disableLink avatarSize={16} />
              </Flex>
            </DescriptionList.Details>
          </Fragment>
        )}
        {environments.length > 0 && (
          <Fragment>
            <DescriptionList.Term>
              {tn('Environment', 'Environments', environments.length)}
            </DescriptionList.Term>
            <DescriptionList.Details>
              <OverflowValue value={environments.join(', ')} />
            </DescriptionList.Details>
          </Fragment>
        )}
        {agents.length > 0 && (
          <Fragment>
            <DescriptionList.Term>
              {tn('Agent', 'Agents', agents.length)}
            </DescriptionList.Term>
            <DescriptionList.Details>
              <OverflowValue value={agents.join(', ')} />
            </DescriptionList.Details>
          </Fragment>
        )}
        <DescriptionList.Term>{t('Result attribute')}</DescriptionList.Term>
        <DescriptionList.Details>
          <ResultAttributeName
            resultAttribute={classifier.resultAttribute}
            align="right"
          />
        </DescriptionList.Details>
        <DescriptionList.Term>{t('Output type')}</DescriptionList.Term>
        <DescriptionList.Details>
          {getOutputTypeLabel(classifier.outputType)}
        </DescriptionList.Details>
        {classifier.createdBy && (
          <Fragment>
            <DescriptionList.Term>{t('Created by')}</DescriptionList.Term>
            <DescriptionList.Details>
              <Flex align="center" justify="end" gap="sm">
                <UserAvatar user={classifier.createdBy} size={16} />
                {userDisplayName(classifier.createdBy, false)}
              </Flex>
            </DescriptionList.Details>
          </Fragment>
        )}
        <DescriptionList.Term>{t('Date created')}</DescriptionList.Term>
        <DescriptionList.Details>
          <DateTime date={classifier.dateAdded} mode="date" year="always" />
        </DescriptionList.Details>
        <DescriptionList.Term>{t('Last modified')}</DescriptionList.Term>
        <DescriptionList.Details>
          <TimeSince date={classifier.dateUpdated} />
        </DescriptionList.Details>
      </DetailsList>
    </Stack>
  );
}

function ClassifierDetailContent({classifier}: {classifier: TelemetryClassifier}) {
  const showEnvironmentFilter = !filterQueryHasEnvironment(classifier.filterQuery);
  const selection = useClassifierPageFilters(classifier);
  const {filter} = useClassifierOutput(classifier);
  const resultKey = getResultAttributeKey(classifier.resultAttribute);
  // The stats cover the last 24 hours, which is all of a new classifier's results.
  const isNew = moment().diff(classifier.dateAdded, 'hours') < 24;
  const getStats = useClassifierListStats(isNew ? [classifier] : [], POLL_INTERVAL_MS);
  const isWaiting =
    classifier.status === 'enabled' && getStats(classifier).data?.classified === 0;
  const conversations = useConversations({
    enabled: !isWaiting,
    baseQuery:
      filter === ALL_RESULTS
        ? `(${resultKey}:true OR ${resultKey}:false)`
        : `${resultKey}:${filter === MATCHES}`,
    pageFilters: {...selection, projects: [Number(classifier.projectId)]},
    perPage: 20,
  });

  return (
    <Layout.Body gap="2xl">
      <Layout.Main>
        <Stack gap="xl">
          <Flex align="center" gap="sm" justify="between" wrap="wrap">
            <Flex align="center" gap="sm" wrap="wrap">
              <PageFilterBar condensed>
                {showEnvironmentFilter && (
                  <EnvironmentPageFilter resetParamsOnChange={RESET_PARAMS_ON_CHANGE} />
                )}
                <DatePageFilter
                  maxPickableDays={CLASSIFIER_MAX_PICKABLE_DAYS}
                  resetParamsOnChange={RESET_PARAMS_ON_CHANGE}
                />
              </PageFilterBar>
              <ClassifierResultFilterSelect classifier={classifier} />
            </Flex>
            <Flex align="center" gap="sm" marginLeft="auto">
              <ClassifierStatusToggle classifier={classifier} />
              <DeleteClassifierButton classifier={classifier} />
            </Flex>
          </Flex>
          <ClassifierDisabledAlert classifier={classifier} />
          {isWaiting ? (
            <EmptyState
              padding="3xl"
              title={t('Waiting for the first results')}
              description={t(
                'Conversations are classified after 20 minutes without activity. Past conversations are not classified.'
              )}
            />
          ) : (
            <Fragment>
              <ClassifierInstancesChart classifier={classifier} />
              <Stack gap="md">
                <Heading as="h3" size="md">
                  {t('Classification results')}
                </Heading>
                <ConversationSearch />
                <ConversationsTable
                  conversations={conversations}
                  columns={['conversation', 'age']}
                />
              </Stack>
            </Fragment>
          )}
        </Stack>
      </Layout.Main>
      <Layout.Side>
        <Stack gap="2xl">
          <ClassifierMonitors classifier={classifier} />
          <ClassifierDetails classifier={classifier} />
          <ClassifierFilters classifier={classifier} />
        </Stack>
      </Layout.Side>
    </Layout.Body>
  );
}

function ClassifierDetailPageFilters({
  classifier,
  children,
}: {
  children: React.ReactNode;
  classifier: TelemetryClassifier;
}) {
  const project = useProjectFromId({project_id: classifier.projectId});
  return (
    <PageFiltersContainer
      shouldForceProject
      forceProject={project}
      defaultSelection={CLASSIFIER_DETAIL_DEFAULT_SELECTION}
      maxPickableDays={CLASSIFIER_MAX_PICKABLE_DAYS}
    >
      {children}
    </PageFiltersContainer>
  );
}

export default function ClassifierDetail() {
  const organization = useOrganization();
  const {classifierId} = useParams<{classifierId: string}>();

  const {
    data: classifier,
    isPending,
    isError,
    error,
    refetch,
  } = useClassifier(classifierId);
  const canEdit = useCanEditClassifier(classifier);
  const {mutate: updateClassifier} = useUpdateClassifier(classifierId);

  return (
    <SentryDocumentTitle
      title={classifier?.name ?? t('Classifier')}
      orgSlug={organization.slug}
    >
      <TopBar.Slot
        name="breadcrumbs"
        title={
          classifier && canEdit
            ? {
                type: 'editable-title',
                value: classifier.name,
                onChange: name =>
                  updateClassifier(
                    {name},
                    {onError: () => toast.error(t('Failed to rename classifier'))}
                  ),
                maxLength: 256,
                errorMessage: t('Please set a name for this classifier'),
                'aria-label': t('Edit classifier name'),
              }
            : {type: 'page-title', label: classifier?.name ?? t('Classifier')}
        }
        items={[
          {
            type: 'link',
            label: t('Classifiers'),
            to: getClassifiersPath(organization.slug),
          },
        ]}
      />
      {isPending ? (
        <LoadingIndicator />
      ) : isError ? (
        <LoadingError
          message={
            error instanceof RequestError && error.status === 404
              ? t('The classifier could not be found.')
              : undefined
          }
          onRetry={refetch}
        />
      ) : (
        <ClassifierDetailPageFilters classifier={classifier}>
          <ClassifierDetailContent classifier={classifier} />
        </ClassifierDetailPageFilters>
      )}
    </SentryDocumentTitle>
  );
}
