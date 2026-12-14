import {Fragment, useCallback, useId, useLayoutEffect, useRef, useState} from 'react';
import styled from '@emotion/styled';
import {useResizeObserver} from '@react-aria/utils';

import {UserAvatar} from '@sentry/scraps/avatar';
import {Button} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {DescriptionList} from '@sentry/scraps/descriptionList';
import {InfoText} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import * as Layout from 'sentry/components/layouts/thirds';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {DatePageFilter} from 'sentry/components/pageFilters/date/datePageFilter';
import {EnvironmentPageFilter} from 'sentry/components/pageFilters/environment/environmentPageFilter';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {Placeholder} from 'sentry/components/placeholder';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tn} from 'sentry/locale';
import {userDisplayName} from 'sentry/utils/formatters';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';
import {TableUrlParams} from 'sentry/views/insights/pages/agents/utils/urlParams';
import {TopBar} from 'sentry/views/navigation/topBar';

import {ClassifiedConversationsTable} from './components/classifiedConversationsTable';
import {ClassifierFilters} from './components/classifierFilters';
import {ClassifierInstancesChart} from './components/classifierInstancesChart';
import {ClassifierResultFilterSelect} from './components/classifierResultFilterSelect';
import {
  ClassifierDisabledAlert,
  ClassifierStatusToggle,
} from './components/classifierStatus';
import {DeleteClassifierButton} from './components/deleteClassifierButton';
import {ResultAttributeName} from './components/resultAttributeName';
import {useClassifier} from './hooks/useClassifier';
import {usePrebuiltClassifiers} from './hooks/usePrebuiltClassifiers';
import {CLASSIFIER_DETAIL_DEFAULT_SELECTION} from './constants';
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
  description,
}: {
  classifier: TelemetryClassifier;
  description: string | undefined;
  typeLabel: string;
}) {
  const project = useProjectFromId({project_id: classifier.projectId});
  const {environments, agents} = getClassifierFilterParts(classifier.filterQuery);

  return (
    <Stack as="section" gap="md">
      <Heading as="h3" size="md">
        {t('Details')}
      </Heading>
      {description && (
        <ClassifierDescription key={classifier.id} description={description} />
      )}
      <DescriptionList striped columns="min-content auto">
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

function ClassifierDescription({description}: {description: string}) {
  const id = useId();
  const ref = useRef<HTMLSpanElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [clipped, setClipped] = useState(false);

  const measure = useCallback(() => {
    const text = ref.current;
    if (text && !expanded) {
      setClipped(text.scrollHeight > text.clientHeight);
    }
  }, [expanded]);
  useLayoutEffect(measure, [measure, description]);
  useResizeObserver({ref, onResize: measure});

  return (
    <Stack gap="xs">
      <DescriptionText
        ref={ref}
        id={id}
        data-expanded={expanded}
        variant="muted"
        density="comfortable"
        wrap="pre-wrap"
        wordBreak="break-word"
        trim={false}
      >
        {description}
      </DescriptionText>
      {clipped && (
        <Flex>
          <Button
            variant="link"
            size="sm"
            aria-controls={id}
            aria-expanded={expanded}
            onClick={() => setExpanded(value => !value)}
          >
            {expanded ? t('Show less') : t('Show more')}
          </Button>
        </Flex>
      )}
    </Stack>
  );
}

const DescriptionText = styled(Text)`
  &[data-expanded='false'] {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 3;
    overflow: hidden;
  }
`;

function ClassifierSidebar({classifier}: {classifier: TelemetryClassifier}) {
  const prebuiltKey = classifier.prebuiltClassifierKey;
  const {data: prebuiltClassifiers, isPending} = usePrebuiltClassifiers(
    classifier.dataset,
    {enabled: prebuiltKey !== null}
  );
  const prebuilt = prebuiltClassifiers?.find(({key}) => key === prebuiltKey);
  const description =
    prebuilt?.description?.trim() || classifier.naturalLanguagePrompt?.trim();

  if (prebuiltKey !== null && isPending) {
    return <ClassifierSidebarSkeleton />;
  }

  return (
    <Stack gap="2xl">
      <ClassifierDetails
        classifier={classifier}
        typeLabel={prebuilt?.name ?? prebuiltKey ?? t('Custom')}
        description={description}
      />
      <ClassifierFilters classifier={classifier} />
    </Stack>
  );
}

function ClassifierDetailContent({classifier}: {classifier: TelemetryClassifier}) {
  const showEnvironmentFilter = !filterQueryHasEnvironment(classifier.filterQuery);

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
                <DatePageFilter resetParamsOnChange={RESET_PARAMS_ON_CHANGE} />
              </PageFilterBar>
              <ClassifierResultFilterSelect classifier={classifier} />
            </Flex>
            <Flex align="center" gap="sm" marginLeft="auto">
              <ClassifierStatusToggle classifier={classifier} />
              <DeleteClassifierButton classifier={classifier} />
            </Flex>
          </Flex>
          <ClassifierDisabledAlert classifier={classifier} />
          <ClassifierInstancesChart classifier={classifier} />
          <Stack gap="md">
            <Heading as="h3" size="md">
              {t('Classification results')}
            </Heading>
            <ClassifiedConversationsTable classifier={classifier} />
          </Stack>
        </Stack>
      </Layout.Main>
      <Layout.Side>
        <ClassifierSidebar classifier={classifier} />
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

  return (
    <SentryDocumentTitle
      title={classifier?.name ?? t('Classifier')}
      orgSlug={organization.slug}
    >
      <TopBar.Slot
        name="breadcrumbs"
        title={{type: 'page-title', label: classifier?.name ?? t('Classifier')}}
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
