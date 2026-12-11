import {Fragment} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';

import {useResponsivePropValue} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import * as Layout from 'sentry/components/layouts/thirds';
import {t, tct} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {DemoTourStep, SharedTourElement} from 'sentry/utils/demoMode/demoTours';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {areAiFeaturesAllowed} from 'sentry/utils/seer/areAiFeaturesAllowed';
import {useOrganization} from 'sentry/utils/useOrganization';
import {ActivitySection} from 'sentry/views/issueDetails/activitySection';
import {useIssueDetails} from 'sentry/views/issueDetails/context';
import {
  IssueDetailsTour,
  IssueDetailsTourContext,
} from 'sentry/views/issueDetails/issueDetailsTour';

import {AutofixSection} from './autofixSection';
import {DetectorSection} from './detectorSection';
import {ExternalIssueSidebarSection} from './externalIssueSidebarSection';
import {FirstLastSeenSection} from './firstLastSeenSection';
import {MergedIssuesSidebarSection} from './mergedSidebarSection';
import {PeopleSection} from './peopleSection';
import {SimilarIssuesSidebarSection} from './similarIssuesSidebarSection';

type Props = {group: Group; project: Project; event?: Event};

export function IssueDetailsSidebar({group, event, project}: Props) {
  const organization = useOrganization();
  const {isSidebarOpen} = useIssueDetails();

  const issueTypeConfig = getConfigForIssueType(group, group.project);
  // Mirror groupDetailsLayout's container-query flip (`{zero, '4xl'}`) so sidebar
  // placement resolves against the same query container and flips at the same
  // point — otherwise placement and the grid/border layout disagree at boundaries.
  const isBottomSidebar =
    useResponsivePropValue({zero: 'bottom', '4xl': 'side'}) === 'bottom';
  const shouldDisplaySidebar = isSidebarOpen || isBottomSidebar;
  // Check if Seer (AI features) will be shown - must match AutofixSection's logic
  // AutofixSection renders when the issue type supports it AND AI features are allowed
  const hasSeerFeatures =
    areAiFeaturesAllowed(organization) &&
    (issueTypeConfig.issueSummary.enabled || issueTypeConfig.autofix);
  const showSeerSection = hasSeerFeatures || issueTypeConfig.resources;

  if (!shouldDisplaySidebar) {
    return null;
  }

  return (
    <SharedTourElement<IssueDetailsTour>
      tourContext={IssueDetailsTourContext}
      id={IssueDetailsTour.SIDEBAR}
      demoTourId={DemoTourStep.ISSUES_DETAIL_SIDEBAR}
      title={hasSeerFeatures ? t('Automate root cause') : t('Share updates')}
      description={
        hasSeerFeatures
          ? tct(
              'Use [link:Seer] to investigate this issue faster. You can also add comments for your team and link tickets to track progress.',
              {
                link: (
                  <ExternalLink href="https://docs.sentry.io/product/ai-in-sentry/seer/" />
                ),
              }
            )
          : t(
              'Leave a comment for a teammate or link your favorite ticketing system - this area helps you collaborate and track progress on the issue.'
            )
      }
      position={isBottomSidebar ? 'top' : 'left-start'}
    >
      {tourProps => (
        <Side {...tourProps} background="primary" isBottomSidebar={isBottomSidebar}>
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
        </Side>
      )}
    </SharedTourElement>
  );
}

const StyledBreak = styled('hr')`
  margin-top: ${p => p.theme.space.lg};
  margin-bottom: ${p => p.theme.space.lg};
  border-color: ${p => p.theme.tokens.border.primary};
`;

const Side = styled(Layout.Side)<{isBottomSidebar: boolean}>`
  position: relative;
  padding: ${p => p.theme.space.lg} ${p => p.theme.space.xl};
  ${p =>
    p.isBottomSidebar &&
    css`
      border-top: 1px solid ${p.theme.tokens.border.primary};
    `}

  > div {
    margin-left: ${p => p.theme.space.xl};
  }

  > [data-disclosure] {
    margin-left: calc(-${p => p.theme.space.lg} + 2px);
  }
`;
