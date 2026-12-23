import {useMemo, useState} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconFilter} from '@sentry/icons/filter';
import {IconSearch} from '@sentry/icons/search';
import {IconSort} from '@sentry/icons/sort';

import {CompactSelect} from '@sentry/scraps/compactSelect';
import {InputGroup} from '@sentry/scraps/input';
import {Container, Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {BreadcrumbsTimeline} from 'sentry/components/events/breadcrumbs/breadcrumbsTimeline';
import {
  BREADCRUMB_TIME_DISPLAY_LOCALSTORAGE_KEY,
  BreadcrumbTimeDisplay,
  getEnhancedBreadcrumbsFromValues,
  useBreadcrumbFilters,
} from 'sentry/components/events/breadcrumbs/utils';
import {
  applyBreadcrumbSearch,
  BREADCRUMB_SORT_LOCALSTORAGE_KEY,
  BREADCRUMB_SORT_OPTIONS,
  BreadcrumbSort,
} from 'sentry/components/events/interfaces/breadcrumbs';
import {t} from 'sentry/locale';
import type {RawCrumb} from 'sentry/types/breadcrumbs';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
import {TraceDrawerSection} from 'sentry/views/performance/traceDetails/traceDrawer/details/traceDrawerSection';

const MAX_BREADCRUMBS_HEIGHT = 400;

export function BreadCrumbs({
  breadcrumbs,
  meta,
}: {
  breadcrumbs: {values: RawCrumb[]};
  meta?: Record<number, any>;
}) {
  const theme = useTheme();
  const [container, setContainer] = useState<HTMLDivElement | null>(null);
  const [search, setSearch] = useState('');
  const [filters, setFilters] = useState<string[]>([]);
  const [timeDisplay] = useLocalStorageState(
    BREADCRUMB_TIME_DISPLAY_LOCALSTORAGE_KEY,
    BreadcrumbTimeDisplay.ABSOLUTE
  );
  const [sort, setSort] = useLocalStorageState(
    BREADCRUMB_SORT_LOCALSTORAGE_KEY,
    BreadcrumbSort.NEWEST
  );

  const enhancedCrumbs = useMemo(
    () =>
      getEnhancedBreadcrumbsFromValues({breadcrumbs: breadcrumbs.values, theme, meta}),
    [breadcrumbs, meta, theme]
  );

  const {filterOptions, applyFilters} = useBreadcrumbFilters(enhancedCrumbs);

  const displayCrumbs = useMemo(() => {
    const sortedCrumbs =
      sort === BreadcrumbSort.OLDEST ? enhancedCrumbs : enhancedCrumbs.toReversed();
    const filteredCrumbs = applyFilters(sortedCrumbs, filters);
    const searchedCrumbs = applyBreadcrumbSearch(filteredCrumbs, search);
    return searchedCrumbs;
  }, [enhancedCrumbs, sort, filters, search, applyFilters]);

  const startTimeString = useMemo(
    () =>
      timeDisplay === BreadcrumbTimeDisplay.RELATIVE
        ? displayCrumbs?.at(0)?.breadcrumb?.timestamp
        : undefined,
    [displayCrumbs, timeDisplay]
  );

  if (enhancedCrumbs.length === 0) {
    return null;
  }

  const actions = (
    <Flex gap="md" align="center" display={{zero: 'none', '2xs': 'flex'}}>
      <Container display={{zero: 'none', sm: 'block'}}>
        <InputGroup>
          <SearchInput
            size="xs"
            value={search}
            onChange={e => setSearch(e.target.value)}
            placeholder={t('Search')}
            aria-label={t('Search Breadcrumbs')}
          />
          <InputGroup.TrailingItems disablePointerEvents>
            <IconSearch size="xs" />
          </InputGroup.TrailingItems>
        </InputGroup>
      </Container>
      <CompactSelect
        size="xs"
        multiple
        clearable
        position="bottom-end"
        menuTitle={t('Filter by')}
        value={filters}
        onChange={options => setFilters(options.map(({value}) => value))}
        options={filterOptions}
        maxMenuHeight={400}
        trigger={props => (
          <OverlayTrigger.Button
            variant="transparent"
            showChevron={false}
            icon={<IconFilter />}
            aria-label={t('Filter Breadcrumbs')}
            title={t('Filter')}
            {...props}
          >
            {filters.length > 0 ? filters.length : ''}
          </OverlayTrigger.Button>
        )}
      />
      <CompactSelect
        size="xs"
        position="bottom-end"
        trigger={props => (
          <OverlayTrigger.IconButton
            variant="transparent"
            icon={<IconSort />}
            aria-label={t('Sort Breadcrumbs')}
            title={t('Sort')}
            {...props}
          />
        )}
        onChange={selectedOption => setSort(selectedOption.value)}
        value={sort}
        options={BREADCRUMB_SORT_OPTIONS}
      />
    </Flex>
  );

  return (
    <BreadcrumbsContainer>
      <TraceDrawerSection
        sectionKey="breadcrumbs"
        title={t('Breadcrumbs')}
        actions={actions}
      >
        <ScrollContainer ref={setContainer}>
          {displayCrumbs.length === 0 ? (
            <Container padding="xl">
              <Text as="div" variant="muted" align="center">
                {t('No breadcrumbs match your search or filters.')}
              </Text>
            </Container>
          ) : (
            <BreadcrumbsTimeline
              breadcrumbs={displayCrumbs}
              startTimeString={startTimeString}
              containerElement={container}
            />
          )}
        </ScrollContainer>
      </TraceDrawerSection>
    </BreadcrumbsContainer>
  );
}

const BreadcrumbsContainer = styled('div')`
  container-type: inline-size;
`;

const SearchInput = styled(InputGroup.Input)`
  width: 180px;
`;

const ScrollContainer = styled('div')`
  max-height: ${MAX_BREADCRUMBS_HEIGHT}px;
  overflow-y: auto;
  padding-right: ${p => p.theme.space.md};
`;
