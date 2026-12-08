import {useState} from 'react';
import styled from '@emotion/styled';
import {useDebouncedValue} from '@tanstack/react-pacer';
import isEqual from 'lodash/isEqual';
import pick from 'lodash/pick';

import {Button} from '@sentry/scraps/button';
import type {SelectOption, SelectSection} from '@sentry/scraps/compactSelect';
import {InfoTip} from '@sentry/scraps/info';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {SearchBarAction} from 'sentry/components/events/interfaces/searchBarAction';
import {t, tct} from 'sentry/locale';
import type {Image} from 'sentry/types/debugImage';
import {CandidateDownloadStatus, ImageStatus} from 'sentry/types/debugImage';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {defined} from 'sentry/utils/defined';

import {Status} from './candidate/status';
import {Candidate} from './candidate';
import {INTERNAL_SOURCE} from './utils';

const filterOptionCategories = {status: t('Status'), source: t('Source')};

type ImageCandidates = NonNullable<Image['candidates']>;

type Props = {
  candidates: ImageCandidates;
  hasReprocessWarning: boolean;
  isLoading: boolean;
  onDelete: (debugId: string) => void;
  organization: Organization;
  projSlug: Project['slug'];
  eventDateReceived?: string;
  imageStatus?: ImageStatus;
};

function getFilterOptions(candidates: ImageCandidates) {
  const filterOptions: Array<SelectSection<string>> = [];

  const candidateStatus = [
    ...new Set(candidates.map(candidate => candidate.download.status)),
  ];

  if (candidateStatus.length > 1) {
    filterOptions.push({
      key: 'status',
      label: filterOptionCategories.status,
      options: candidateStatus.map(status => ({
        value: `status-${status}`,
        textValue: status,
        label: <Status status={status} />,
      })),
    });
  }

  const candidateSources = [
    ...new Set(candidates.map(candidate => candidate.source_name ?? t('Unknown'))),
  ];

  if (candidateSources.length > 1) {
    filterOptions.push({
      key: 'source',
      label: filterOptionCategories.source,
      options: candidateSources.map(sourceName => ({
        value: `source-${sourceName}`,
        label: sourceName,
      })),
    });
  }

  return filterOptions;
}

function getDefaultFilterSelections(
  candidates: ImageCandidates,
  imageStatus: ImageStatus | undefined
) {
  return (
    getFilterOptions(candidates).find(section => section.key === 'status')?.options ?? []
  ).filter(
    opt =>
      opt.value !== `status-${CandidateDownloadStatus.NOT_FOUND}` ||
      imageStatus === ImageStatus.MISSING
  );
}

function filterCandidatesBySearch(candidates: ImageCandidates, searchTerm: string) {
  if (!searchTerm.trim()) {
    return candidates;
  }

  // Slightly hacky, but it works
  // the string is being `stringify`d here in order to match exactly the same `stringify`d string of the loop
  const searchFor = JSON.stringify(searchTerm)
    // it replaces double backslash generate by JSON.stringify with single backslash
    .replace(/((^")|("$))/g, '')
    .toLocaleLowerCase();

  return candidates.filter(obj =>
    Object.keys(pick(obj, ['source_name', 'location'])).some(key => {
      const info = obj[key as keyof typeof obj];

      if (key === 'location' && typeof Number(info) === 'number') {
        return false;
      }

      // eslint-disable-next-line @typescript-eslint/no-base-to-string
      if (!defined(info) || !String(info).trim()) {
        return false;
      }

      return JSON.stringify(info)
        .replace(/((^")|("$))/g, '')
        .toLocaleLowerCase()
        .trim()
        .includes(searchFor);
    })
  );
}

function filterCandidatesBySelections(
  candidates: ImageCandidates,
  filterSelections: Array<SelectOption<string>>
) {
  const checkedStatusOptions = new Set(
    filterSelections
      .filter(option => option.value.split('-')[0] === 'status')
      .map(option => option.value.split('-')[1])
  );

  const checkedSourceOptions = new Set(
    filterSelections
      .filter(option => option.value.split('-')[0] === 'source')
      .map(option => option.value.split('-')[1])
  );

  if (filterSelections.length === 0) {
    return candidates;
  }

  if (checkedStatusOptions.size > 0) {
    const filteredByStatus = candidates.filter(candidate =>
      checkedStatusOptions.has(candidate.download.status)
    );

    if (checkedSourceOptions.size === 0) {
      return filteredByStatus;
    }

    return filteredByStatus.filter(candidate =>
      checkedSourceOptions.has(candidate?.source_name ?? '')
    );
  }

  return candidates.filter(candidate =>
    checkedSourceOptions.has(candidate?.source_name ?? '')
  );
}

export function Candidates({
  organization,
  projSlug,
  onDelete,
  isLoading,
  candidates,
  eventDateReceived,
  hasReprocessWarning,
  imageStatus,
}: Props) {
  const [searchTerm, setSearchTerm] = useState('');
  const [debouncedSearchTerm] = useDebouncedValue(searchTerm, {wait: 300});
  const [filterSelections, setFilterSelections] = useState(() =>
    getDefaultFilterSelections(candidates, imageStatus)
  );

  const [previousCandidates, setPreviousCandidates] = useState(candidates);
  if (!isEqual(previousCandidates, candidates)) {
    setPreviousCandidates(candidates);
    setFilterSelections(getDefaultFilterSelections(candidates, imageStatus));
  }

  const filterOptions = getFilterOptions(candidates);

  // Clearing the search applies right away, typing is debounced.
  const filteredCandidatesBySearch = filterCandidatesBySearch(
    candidates,
    searchTerm ? debouncedSearchTerm : ''
  );
  const filteredCandidatesByFilter = filterCandidatesBySelections(
    filteredCandidatesBySearch,
    filterSelections
  );

  const haveCandidatesOkOrDeletedDebugFile = candidates.some(
    candidate =>
      (candidate.download.status === CandidateDownloadStatus.OK &&
        candidate.source === INTERNAL_SOURCE) ||
      candidate.download.status === CandidateDownloadStatus.DELETED
  );
  const haveCandidatesAtLeastOneAction =
    haveCandidatesOkOrDeletedDebugFile || hasReprocessWarning;

  function getEmptyMessage() {
    if (filteredCandidatesByFilter.length) {
      return {};
    }

    const hasActiveFilter = filterSelections.length > 0;

    if (searchTerm || hasActiveFilter) {
      return {
        emptyMessage: t('Sorry, no debug files match your search query'),
        emptyAction: hasActiveFilter ? (
          <Button onClick={() => setFilterSelections([])} variant="primary">
            {t('Reset filter')}
          </Button>
        ) : (
          <Button onClick={() => setSearchTerm('')} variant="primary">
            {t('Clear search bar')}
          </Button>
        ),
      };
    }

    return {emptyMessage: t('There are no debug files to be displayed')};
  }

  const {emptyMessage, emptyAction} = getEmptyMessage();

  return (
    <Grid gap="lg">
      <Flex
        direction={{zero: 'column', xl: 'row'}}
        gap={{zero: 'sm', xl: '0'}}
        wrap={{xl: 'wrap'}}
      >
        <Text bold variant="muted">
          {textProps => (
            <Grid
              {...textProps}
              align="center"
              columns="repeat(2, max-content)"
              flex={1}
              gap="xs"
              height="32px"
              marginBottom={{zero: '0', xl: 'md'}}
              paddingRight="3xl"
            >
              {t('Debug File Candidates')}
              <InfoTip
                title={tct(
                  'These are the Debug Information Files (DIFs) corresponding to this image which have been looked up on [docLink:symbol servers] during the processing of the stacktrace.',
                  {
                    docLink: (
                      <ExternalLink href="https://docs.sentry.io/platforms/native/data-management/debug-files/symbol-servers/" />
                    ),
                  }
                )}
                size="xs"
                position="top"
              />
            </Grid>
          )}
        </Text>
        {!!candidates.length && (
          <SearchBarAction
            query={searchTerm}
            onChange={value => setSearchTerm(value ?? '')}
            placeholder={t('Search debug file candidates')}
            filterOptions={filterOptions}
            filterSelections={filterSelections}
            onFilterChange={setFilterSelections}
          />
        )}
      </Flex>
      <StyledSimpleTable
        hasActions={haveCandidatesAtLeastOneAction}
        header={
          <ResponsiveHeaderRow>
            <Table.HeaderCell>{t('Status')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Information')}</Table.HeaderCell>
            {haveCandidatesAtLeastOneAction && <Table.HeaderCell />}
          </ResponsiveHeaderRow>
        }
      >
        {isLoading && <Table.Loading />}
        {!isLoading && !filteredCandidatesByFilter.length && (
          <Table.Empty>
            <Stack align="center" gap="xl">
              {emptyMessage}
              {emptyAction}
            </Stack>
          </Table.Empty>
        )}
        {!isLoading &&
          filteredCandidatesByFilter.map((candidate, index) => (
            <Candidate
              key={index}
              candidate={candidate}
              organization={organization}
              projSlug={projSlug}
              eventDateReceived={eventDateReceived}
              hasReprocessWarning={hasReprocessWarning}
              haveCandidatesAtLeastOneAction={haveCandidatesAtLeastOneAction}
              onDelete={onDelete}
            />
          ))}
      </StyledSimpleTable>
    </Grid>
  );
}

const StyledSimpleTable = styled(Table, {
  shouldForwardProp: prop => prop !== 'hasActions',
})<{hasActions: boolean}>`
  grid-template-columns: max-content 1fr;

  height: 100%;

  @container (min-width: ${p => p.theme.container.lg}) {
    grid-template-columns: ${p =>
      p.hasActions ? 'max-content 1fr max-content' : 'max-content 1fr'};
  }
`;

const ResponsiveHeaderRow = styled(Table.HeaderRow)`
  display: none;

  @container (min-width: ${p => p.theme.container.lg}) {
    display: grid;
  }
`;
