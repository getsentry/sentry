import {Fragment} from 'react';
import {useResolvedPath} from 'react-router';
import styled from '@emotion/styled';

import {LinkTabs} from '@sentry/scraps/tabs';

import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {useParams} from 'sentry/utils/useParams';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';
import {ProjectPermissionAlert} from 'sentry/views/settings/project/projectPermissionAlert';
import {useProjectSettingsOutlet} from 'sentry/views/settings/project/projectSettingsLayout';

import {GroupTombstones} from './groupTombstones';
import {ProjectFiltersChart} from './projectFiltersChart';
import {ProjectFiltersSettings} from './projectFiltersSettings';

export default function ProjectFilters() {
  const params = useParams<{filterType: string; projectId: string}>();
  const {projectId, filterType} = params;
  const {project} = useProjectSettingsOutlet();
  const dataFiltersTo = useResolvedPath('data-filters/');
  const discardedGroupsTo = useResolvedPath('discarded-groups/');

  if (!project) {
    return null;
  }

  const hasDiscardGroups = project.features.includes('discard-groups');

  // Unknown or gated :filterType segments (stale links, old URLs from before a
  // rename) fall back to data filters, so the highlighted tab always matches
  // the content actually rendered below.
  const activeTab =
    filterType === 'discarded-groups' && hasDiscardGroups
      ? 'discarded-groups'
      : 'data-filters';

  return (
    <Fragment>
      <SentryDocumentTitle title={t('Inbound Filters')} projectSlug={projectId} />
      <SettingsPageHeader
        title={t('Inbound Data Filters')}
        subtitle={t(
          'Filters allow you to prevent Sentry from storing events in certain situations. Filtered events are tracked separately from rate limits, and do not apply to any project quotas.'
        )}
      />

      <ProjectPermissionAlert project={project} />

      <div>
        <ProjectFiltersChart project={project} />

        {hasDiscardGroups && (
          <TabsContainer>
            <LinkTabs aria-label={t('Project filters')} value={activeTab}>
              {({TabList}) => (
                <TabList>
                  <TabList.Item key="data-filters" to={dataFiltersTo}>
                    {t('Data Filters')}
                  </TabList.Item>
                  <TabList.Item key="discarded-groups" to={discardedGroupsTo}>
                    {t('Discarded Issues')}
                  </TabList.Item>
                </TabList>
              )}
            </LinkTabs>
          </TabsContainer>
        )}

        {activeTab === 'discarded-groups' ? (
          <GroupTombstones project={project} />
        ) : (
          <ProjectFiltersSettings project={project} params={params} />
        )}
      </div>
    </Fragment>
  );
}

const TabsContainer = styled('div')`
  margin-bottom: ${p => p.theme.space.xl};
`;
