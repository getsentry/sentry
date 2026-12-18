import {Fragment} from 'react';

import {UserAvatar} from '@sentry/scraps/avatar';
import {LinkButton} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {DescriptionList} from '@sentry/scraps/descriptionList';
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
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {Placeholder} from 'sentry/components/placeholder';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tn} from 'sentry/locale';
import {userDisplayName} from 'sentry/utils/formatters';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {EXPLORE_AGENTS_SUB_PATH} from 'sentry/utils/url/conversationPathnames';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';
import {TableUrlParams} from 'sentry/views/insights/pages/agents/utils/urlParams';
import {TopBar} from 'sentry/views/navigation/topBar';

import {ClassifiedConversationsTable} from './components/classifiedConversationsTable';
import {ClassifierFilters} from './components/classifierFilters';
import {ClassifierInstancesChart} from './components/classifierInstancesChart';
import {ClassifierSetUpAlertsButton} from './components/classifierMonitors';
import {ClassifierResultFilterSelect} from './components/classifierResultFilterSelect';
import {
  ClassifierDisabledAlert,
  ClassifierStatusToggle,
} from './components/classifierStatus';
import {ClassifierOverflowMenu} from './components/deleteClassifierButton';
import {ResultAttributeName} from './components/resultAttributeName';
import {useCanEditClassifier} from './hooks/useCanEditClassifier';
import {useClassifier, useUpdateClassifier} from './hooks/useClassifier';
import {usePrebuiltClassifiers} from './hooks/usePrebuiltClassifiers';
import {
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
} from './utils';

const RESET_PARAMS_ON_CHANGE = [TableUrlParams.CURSOR];

function OverflowValue({value}: {value: string}) {
  return (
    <InfoText title={value} mode="overflowOnly" variant="inherit">
      {value}
    </InfoText>
  );
}

function ClassifierDetails({
  classifier,
  typeLabel,
}: {
  classifier: TelemetryClassifier;
  typeLabel: string;
}) {
  const project = useProjectFromId({project_id: classifier.projectId});
  const {environments, agents} = getClassifierFilterParts(classifier.filterQuery);

  // Design prototype: values are left-aligned under their terms, and the
  // description is its own section above.
  return (
    <Stack as="section" gap="md">
      <Heading as="h3" size="md">
        {t('Details')}
      </Heading>
      <DescriptionList columns="max-content minmax(0, 1fr)" gap="sm xl">
        <DescriptionList.Term>{t('Type')}</DescriptionList.Term>
        <DescriptionList.Details>
          <OverflowValue value={typeLabel} />
        </DescriptionList.Details>
        <DescriptionList.Term>{t('Dataset')}</DescriptionList.Term>
        <DescriptionList.Details>
          {getDatasetLabel(classifier.dataset)}
        </DescriptionList.Details>
        {project && (
          <Fragment>
            <DescriptionList.Term>{t('Project')}</DescriptionList.Term>
            <DescriptionList.Details>
              <ProjectBadge project={project} disableLink avatarSize={16} />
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
          <ResultAttributeName resultAttribute={classifier.resultAttribute} />
        </DescriptionList.Details>
        <DescriptionList.Term>{t('Output type')}</DescriptionList.Term>
        <DescriptionList.Details>
          {getOutputTypeLabel(classifier.outputType)}
        </DescriptionList.Details>
        {classifier.createdBy && (
          <Fragment>
            <DescriptionList.Term>{t('Created by')}</DescriptionList.Term>
            <DescriptionList.Details>
              <Flex align="center" gap="sm">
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
      </DescriptionList>
    </Stack>
  );
}

function ClassifierSidebarSkeleton() {
  return (
    <Stack gap="md">
      <Placeholder width="80px" height="20px" />
      <Stack gap="sm">
        {Array.from({length: 8}, (_, index) => (
          <Placeholder key={index} height="20px" />
        ))}
      </Stack>
    </Stack>
  );
}

function useClassifierPrebuilt(classifier: TelemetryClassifier) {
  const prebuiltKey = classifier.prebuiltClassifierKey;
  const {data: prebuiltClassifiers, isPending} = usePrebuiltClassifiers(
    classifier.dataset,
    {enabled: prebuiltKey !== null}
  );
  const prebuilt = prebuiltClassifiers?.find(({key}) => key === prebuiltKey);
  return {
    isPending: prebuiltKey !== null && isPending,
    typeLabel: prebuilt?.name ?? prebuiltKey ?? t('Custom'),
    description:
      prebuilt?.description?.trim() || classifier.naturalLanguagePrompt?.trim(),
  };
}

function ClassifierSidebar({classifier}: {classifier: TelemetryClassifier}) {
  const {isPending, typeLabel, description} = useClassifierPrebuilt(classifier);

  if (isPending) {
    return <ClassifierSidebarSkeleton />;
  }

  return (
    <Stack gap="2xl">
      {description && (
        <Stack as="section" gap="md">
          <Heading as="h3" size="md">
            {t('Description')}
          </Heading>
          <Text
            variant="muted"
            density="comfortable"
            wrap="pre-wrap"
            wordBreak="break-word"
          >
            {description}
          </Text>
        </Stack>
      )}
      <ClassifierDetails classifier={classifier} typeLabel={typeLabel} />
      <ClassifierFilters classifier={classifier} />
    </Stack>
  );
}

/**
 * Design prototype: opens Agent tracing scoped to the classifier's project and
 * the current time range. It doesn't filter by the classifier's result yet.
 */
function ViewInAgentTracingButton({classifier}: {classifier: TelemetryClassifier}) {
  const organization = useOrganization();
  const {selection} = usePageFilters();

  return (
    <LinkButton
      size="sm"
      to={{
        pathname: normalizeUrl(
          `/organizations/${organization.slug}/explore/${EXPLORE_AGENTS_SUB_PATH}/`
        ),
        query: {
          project: classifier.projectId,
          environment: selection.environments,
          ...normalizeDateTimeParams(selection.datetime),
        },
      }}
    >
      {t('View in agent tracing')}
    </LinkButton>
  );
}

function ClassifierDetailContent({classifier}: {classifier: TelemetryClassifier}) {
  const showEnvironmentFilter = !filterQueryHasEnvironment(classifier.filterQuery);

  return (
    <Fragment>
      <Layout.Body gap="2xl">
        <Layout.Main>
          <Stack gap="xl">
            {/* Design prototype: the all / matches / non-matches dropdown stays for
              now; whether to keep it is still an open question. */}
            <Flex align="center" gap="sm" wrap="wrap">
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
                <ClassifierSetUpAlertsButton classifier={classifier} />
                <ClassifierOverflowMenu classifier={classifier} />
              </Flex>
            </Flex>
            <ClassifierDisabledAlert classifier={classifier} />
            <ClassifierInstancesChart classifier={classifier} />
            <Stack gap="md">
              <Flex align="center" justify="between" gap="md">
                <Heading as="h3" size="md">
                  {t('Classification results')}
                </Heading>
                <ViewInAgentTracingButton classifier={classifier} />
              </Flex>
              <ClassifiedConversationsTable classifier={classifier} />
            </Stack>
          </Stack>
        </Layout.Main>
        <Layout.Side>
          <ClassifierSidebar classifier={classifier} />
        </Layout.Side>
      </Layout.Body>
    </Fragment>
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
