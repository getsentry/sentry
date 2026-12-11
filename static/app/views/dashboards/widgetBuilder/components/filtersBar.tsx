import styled from '@emotion/styled';

import {Container, Flex} from '@sentry/scraps/layout';
import {Tooltip} from '@sentry/scraps/tooltip';

import {DatePageFilter} from 'sentry/components/pageFilters/date/datePageFilter';
import {EnvironmentPageFilter} from 'sentry/components/pageFilters/environment/environmentPageFilter';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {ProjectPageFilter} from 'sentry/components/pageFilters/project/projectPageFilter';
import {ReleasesSortOption} from 'sentry/constants/releases';
import {t} from 'sentry/locale';
import {ReleasesSelectControl} from 'sentry/views/dashboards/releasesSelectControl';

export function WidgetBuilderFilterBar({releases}: {releases: string[]}) {
  return (
    <Tooltip
      title={t('Changes to these filters can only be made at the dashboard level')}
      skipWrapper
    >
      <Flex wrap="wrap" gap="lg" containerType="inline-size">
        <Container background="primary" radius="md" minWidth={0}>
          <StyledPageFilterBar condensed>
            <ProjectPageFilter disabled />
            <EnvironmentPageFilter disabled />
            <DatePageFilter disabled />
          </StyledPageFilterBar>
        </Container>
        <Flex background="primary" radius="md" minWidth={0}>
          <ReleasesSelectControl
            isDisabled
            selectedReleases={releases}
            sortBy={ReleasesSortOption.DATE}
          />
        </Flex>
      </Flex>
    </Tooltip>
  );
}

const StyledPageFilterBar = styled(PageFilterBar)`
  & > div:last-child > button {
    min-width: calc(100% + 2px);
  }
`;
