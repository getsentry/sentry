import {Fragment} from 'react';

import {InfoText} from '@sentry/scraps/info';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {defined} from 'sentry/utils/defined';
import {oxfordizeArray} from 'sentry/utils/oxfordizeArray';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {makeIssueViewLocation} from 'sentry/views/issueList/issueViews/getIssueViewQueryParams';
import {useIssueViewUnsavedChanges} from 'sentry/views/issueList/issueViews/useIssueViewUnsavedChanges';
import {SecondaryNavigation} from 'sentry/views/navigation/secondary/components';

import {IssueViewQueryCount} from './issueViewQueryCount';
import type {IssueView} from './issueViewUtils';

interface IssueViewItemProps {
  isActive: boolean;
  view: IssueView;
}

export function IssueViewItem({view, isActive}: IssueViewItemProps) {
  const organization = useOrganization();
  const {projects} = useProjects();

  const {hasUnsavedChanges, changedParams} = useIssueViewUnsavedChanges();

  const projectPlatforms = projects
    .filter(p => view.projects.map(String).includes(p.id))
    .map(p => p.platform)
    .filter(defined);

  return (
    <SecondaryNavigation.ReorderableLink
      to={makeIssueViewLocation({orgSlug: organization.slug, view})}
      isActive={isActive}
      analyticsItemName="issues_view_starred"
      icon={
        <SecondaryNavigation.ProjectIcon
          projectPlatforms={projectPlatforms}
          allProjects={view.projects.length === 1 && view.projects[0] === -1}
        />
      }
      trailingItems={
        <Flex align="center">
          <IssueViewQueryCount view={view} isActive={isActive} />
          {isActive && hasUnsavedChanges && changedParams && (
            <Tooltip
              aria-label={t('Unsaved filters')}
              title={constructUnsavedTooltipTitle(changedParams)}
              position="top"
              skipWrapper
            >
              <SecondaryNavigation.Indicator variant="accent" />
            </Tooltip>
          )}
        </Flex>
      }
      onNavigate={() => {
        trackAnalytics('issue_views.switched_views', {
          leftNav: true,
          organization: organization.slug,
        });
      }}
    >
      <InfoText title={view.label} position="top" mode="overflowOnly" variant="inherit">
        {view.label}
      </InfoText>
    </SecondaryNavigation.ReorderableLink>
  );
}

const READABLE_PARAM_MAPPING = {
  query: t('query'),
  querySort: t('sort'),
  projects: t('projects'),
  environments: t('environments'),
  timeFilters: t('time range'),
};

const constructUnsavedTooltipTitle = (changedParams: {
  environments: boolean;
  projects: boolean;
  query: boolean;
  querySort: boolean;
  timeFilters: boolean;
}) => {
  const changedParamsArray = Object.keys(changedParams)
    .filter(k => changedParams[k as keyof typeof changedParams])
    .map(k => READABLE_PARAM_MAPPING[k as keyof typeof READABLE_PARAM_MAPPING]);

  return (
    <Fragment>
      {t(
        "This view's %s filters have not been saved.",
        <Text bold>{oxfordizeArray(changedParamsArray)}</Text>
      )}
    </Fragment>
  );
};
