import {Fragment} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {IconChevron} from '@sentry/icons/chevron';
import {IconSearch} from '@sentry/icons/search';

import {Button} from '@sentry/scraps/button';
import {Input} from '@sentry/scraps/input';
import {Flex, Grid} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import type {ModalRenderProps} from '@sentry/scraps/modal/store';
import {Heading} from '@sentry/scraps/text';
import type {Theme} from '@sentry/scraps/theme';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {DashboardFilters, Widget} from 'sentry/views/dashboards/types';
import {getWidgetDiscoverUrl} from 'sentry/views/dashboards/utils';

type DashboardWidgetQuerySelectorModalOptions = {
  dashboardFilters: DashboardFilters | undefined;
  organization: Organization;
  widget: Widget;
};

type Props = ModalRenderProps & DashboardWidgetQuerySelectorModalOptions;

export function DashboardWidgetQuerySelectorModal(props: Props) {
  const {organization, widget, Body, Header, dashboardFilters} = props;
  const {selection} = usePageFilters();

  const renderQueries = () => {
    const querySearchBars = widget.queries.map((query, index) => {
      const discoverLocation = getWidgetDiscoverUrl(
        {...widget, queries: [query]},
        dashboardFilters,
        selection,
        organization
      );
      return (
        <Fragment key={index}>
          <Flex marginBottom="md" gap="md">
            <Grid
              align="start"
              background="secondary"
              borderColor="primary"
              columns="max-content 1fr max-content"
              flexGrow={1}
              gap="md"
              padding="md"
              position="relative"
              radius="md"
            >
              <Flex
                as="label"
                htmlFor="smart-search-input"
                aria-label={t('Search events')}
                padding="xs 0"
                css={theme => ({color: theme.tokens.content.secondary})}
              >
                <IconSearch />
              </Flex>
              <StyledInput value={query.conditions} disabled />
            </Grid>
            <Link to={discoverLocation}>
              <Button
                variant="primary"
                icon={<IconChevron size="xs" direction="right" />}
                onClick={() => {
                  trackAnalytics('dashboards_views.query_selector.selected', {
                    organization,
                    widget_type: widget.displayType,
                  });
                }}
                aria-label={t('Open in Explore')}
              />
            </Link>
          </Flex>
        </Fragment>
      );
    });
    return querySearchBars;
  };

  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h4">{widget.title}</Heading>
      </Header>
      <Body>
        <p>
          {t(
            'Multiple queries were used to create this widget visualization. Which query would you like to view in Explore?'
          )}
        </p>
        {renderQueries()}
      </Body>
    </Fragment>
  );
}

const StyledInput = styled(Input)`
  text-overflow: ellipsis;
  padding: 0px;
  box-shadow: none;
  height: auto;
  &:disabled {
    border: none;
    cursor: default;
  }
`;
export const modalCss = (theme: Theme) => css`
  width: 100%;
  max-width: 700px;
  margin: calc(2 * ${theme.space['3xl']} + ${theme.space.sm}) auto;
`;
