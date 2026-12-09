import {Fragment} from 'react';
import styled from '@emotion/styled';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {ActivitySection} from 'sentry/views/issueDetails/activitySection';

import {AutofixSection} from './autofixSection';
import {DetectorSection} from './detectorSection';
import {ExternalIssueSidebarSection} from './externalIssueSidebarSection';
import {FirstLastSeenSection} from './firstLastSeenSection';
import {MergedIssuesSidebarSection} from './mergedSidebarSection';
import {PeopleSection} from './peopleSection';
import {SimilarIssuesSidebarSection} from './similarIssuesSidebarSection';

interface IssueDetailsSidebarContentProps {
  group: Group;
  project: Project;
  showSeerSection: boolean;
  event?: Event;
}

export function IssueDetailsSidebarContent({
  group,
  event,
  project,
  showSeerSection,
}: IssueDetailsSidebarContentProps) {
  const issueTypeConfig = getConfigForIssueType(group, group.project);

  return (
    <Fragment>
      <FirstLastSeenSection group={group} event={event} />
      <StyledBreak />
      {showSeerSection && (
        <ErrorBoundary mini>
          <AutofixSection group={group} project={project} />
        </ErrorBoundary>
      )}
      <ErrorBoundary mini>
        <ExternalIssueSidebarSection group={group} event={event} />
      </ErrorBoundary>
      <ErrorBoundary mini>
        <ActivitySection group={group} />
      </ErrorBoundary>
      <PeopleSection participants={group.participants} seenBy={group.seenBy} />
      {issueTypeConfig.similarIssues.enabled && (
        <Fragment>
          <SimilarIssuesSidebarSection />
          <StyledBreak />
        </Fragment>
      )}
      {issueTypeConfig.mergedIssues.enabled && (
        <Fragment>
          <MergedIssuesSidebarSection />
          <StyledBreak />
        </Fragment>
      )}
      {issueTypeConfig.detector.enabled && (
        <DetectorSection group={group} project={project} />
      )}
    </Fragment>
  );
}

const StyledBreak = styled('hr')`
  margin-top: ${p => p.theme.space.lg};
  margin-bottom: ${p => p.theme.space.lg};
  border-color: ${p => p.theme.tokens.border.primary};
`;
