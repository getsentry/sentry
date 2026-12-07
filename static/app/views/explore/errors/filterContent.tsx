import {Container} from '@sentry/scraps/layout';

import * as Layout from 'sentry/components/layouts/thirds';
import {DatePageFilter} from 'sentry/components/pageFilters/date/datePageFilter';
import {EnvironmentPageFilter} from 'sentry/components/pageFilters/environment/environmentPageFilter';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {ProjectPageFilter} from 'sentry/components/pageFilters/project/projectPageFilter';
import {SearchQueryBuilderProvider} from 'sentry/components/searchQueryBuilder/context';
import {t} from 'sentry/locale';
import {ExploreFilterSection} from 'sentry/views/explore/components/styles';
import {TraceItemSearchQueryBuilder} from 'sentry/views/explore/components/traceItemSearchQueryBuilder';
import {TraceItemDataset} from 'sentry/views/explore/types';

export function ErrorsFilterSection() {
  return (
    <Layout.Main width="full">
      <SearchQueryBuilderProvider
        filterKeys={{}}
        getTagValues={() => Promise.resolve([])}
        initialQuery=""
        searchSource="errors-filter"
        placeholder={t('Search for errors, users, tags, and more')}
      >
        <ExploreFilterSection>
          <Container minWidth={0} justifySelf={{zero: 'stretch', sm: 'start'}}>
            <PageFilterBar>
              <ProjectPageFilter />
              <EnvironmentPageFilter />
              <DatePageFilter />
            </PageFilterBar>
          </Container>

          <Container minWidth={0}>
            <TraceItemSearchQueryBuilder
              initialQuery=""
              searchSource="errors-filter"
              booleanAttributes={{}}
              booleanSecondaryAliases={{}}
              itemType={TraceItemDataset.ERRORS}
              numberAttributes={{}}
              numberSecondaryAliases={{}}
              stringAttributes={{}}
              stringSecondaryAliases={{}}
            />
          </Container>
        </ExploreFilterSection>
      </SearchQueryBuilderProvider>
    </Layout.Main>
  );
}
