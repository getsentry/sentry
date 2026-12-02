import {IconAdd} from '@sentry/icons/add';
import {parseAsStringLiteral, useQueryStates} from 'nuqs';

import {LinkButton} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Pagination} from '@sentry/scraps/pagination';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';

import {Feature} from 'sentry/components/acl/feature';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import * as Layout from 'sentry/components/layouts/thirds';
import {NoAccess} from 'sentry/components/noAccess';
import {SearchBar} from 'sentry/components/searchBar';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import type {Sort} from 'sentry/utils/discover/fields';
import {getPaginationProps} from 'sentry/utils/pagination';
import {encodeSort} from 'sentry/utils/queryString';
import {parseAsSort} from 'sentry/utils/url/parseAsSort';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useGetSavedFormulas} from 'sentry/views/explore/hooks/useGetSavedFormulas';
import {parseAsScalar} from 'sentry/views/explore/queryParams/parsers';
import {TopBar} from 'sentry/views/navigation/topBar';

import {makeSavedFormulasPathname} from './pathnames';
import {SavedFormulasTable} from './savedFormulasTable';

const CREATOR_FILTERS = ['all', 'sentry', 'custom'] as const;
type CreatorFilter = (typeof CREATOR_FILTERS)[number];

const PREBUILT_BY_CREATOR_FILTER: Record<CreatorFilter, boolean | undefined> = {
  all: undefined,
  sentry: true,
  custom: false,
};

export default function SavedFormulasView() {
  const organization = useOrganization();
  const [{cursor, sort: sortParam, query, creator}, setQueryParams] = useQueryStates(
    {
      cursor: parseAsScalar,
      sort: parseAsSort,
      query: parseAsScalar,
      creator: parseAsStringLiteral(CREATOR_FILTERS).withDefault('all'),
    },
    {history: 'push'}
  );

  const sort: Sort = sortParam ?? {field: 'name', kind: 'asc'};
  const {formulas, pageLinks, isPending, isError} = useGetSavedFormulas({
    cursor: cursor ?? undefined,
    name: query ?? undefined,
    prebuilt: PREBUILT_BY_CREATOR_FILTER[creator],
    sortBy: encodeSort(sort),
  });

  return (
    <SentryDocumentTitle title={t('Saved Formulas')} orgSlug={organization.slug}>
      <Feature
        features="organizations:explore-saved-formulas"
        organization={organization}
        renderDisabled={NoAccess}
      >
        <ErrorBoundary>
          <Stack flex={1}>
            <TopBar.Slot
              name="breadcrumbs"
              title={{type: 'page-title', label: t('Saved Formulas')}}
            />

            <Layout.Body>
              <Layout.Main width="full">
                <Flex align="center" gap="md" paddingBottom="md">
                  <Container flex="1">
                    <SearchBar
                      defaultQuery={query ?? undefined}
                      placeholder={t('Search formulas by name')}
                      onSearch={newQuery =>
                        void setQueryParams({query: newQuery || null, cursor: null})
                      }
                    />
                  </Container>
                  <SegmentedControl<CreatorFilter>
                    aria-label={t('Created by')}
                    value={creator}
                    onChange={value =>
                      void setQueryParams({
                        creator: value === 'all' ? null : value,
                        cursor: null,
                      })
                    }
                  >
                    <SegmentedControl.Item key="all">{t('All')}</SegmentedControl.Item>
                    <SegmentedControl.Item key="sentry">
                      {t('Sentry')}
                    </SegmentedControl.Item>
                    <SegmentedControl.Item key="custom">
                      {t('Custom')}
                    </SegmentedControl.Item>
                  </SegmentedControl>
                  <LinkButton
                    variant="primary"
                    icon={<IconAdd />}
                    to={makeSavedFormulasPathname({organization, path: '/new/'})}
                  >
                    {t('Create Formula')}
                  </LinkButton>
                </Flex>
                <SavedFormulasTable
                  formulas={formulas}
                  isPending={isPending}
                  isError={isError}
                  sort={sort}
                />
                <Pagination {...getPaginationProps(pageLinks)} />
              </Layout.Main>
            </Layout.Body>
          </Stack>
        </ErrorBoundary>
      </Feature>
    </SentryDocumentTitle>
  );
}
