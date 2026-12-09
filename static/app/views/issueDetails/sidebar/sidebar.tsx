import {lazy} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';

import {useResponsivePropValue} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {ISSUE_DETAILS_LAZY_RENDER_OBSERVER_OPTIONS} from 'sentry/components/events/issueDetailsLazyRender';
import * as Layout from 'sentry/components/layouts/thirds';
import {LazyLoad} from 'sentry/components/lazyLoad';
import {LazyRender} from 'sentry/components/lazyRender';
import {Placeholder} from 'sentry/components/placeholder';
import {t, tct} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {DemoTourStep, SharedTourElement} from 'sentry/utils/demoMode/demoTours';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {areAiFeaturesAllowed} from 'sentry/utils/seer/areAiFeaturesAllowed';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useIssueDetails} from 'sentry/views/issueDetails/context';
import {
  IssueDetailsTour,
  IssueDetailsTourContext,
} from 'sentry/views/issueDetails/issueDetailsTour';

// Once the chunk is here there is nothing left to defer, and rendering right
// away keeps the sidebar from flashing a placeholder on every issue change.
let sidebarContentLoaded = false;

const LazyIssueDetailsSidebarContent = lazy(() =>
  import('./sidebarContent').then(module => {
    sidebarContentLoaded = true;
    return {default: module.IssueDetailsSidebarContent};
  })
);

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
        <Side {...tourProps} isBottomSidebar={isBottomSidebar}>
          {/* In the stacked layout the sidebar sits below the event, so its
              code waits until it is scrolled near the viewport. Beside the
              event it is on screen from the first paint, so there is nothing
              to wait for. */}
          <LazyRender
            disabled={sidebarContentLoaded || !isBottomSidebar}
            withoutContainer
            containerHeight={200}
            observerOptions={ISSUE_DETAILS_LAZY_RENDER_OBSERVER_OPTIONS}
          >
            <LazyLoad
              LazyComponent={LazyIssueDetailsSidebarContent}
              loadingFallback={<Placeholder height="200px" />}
              group={group}
              event={event}
              project={project}
              showSeerSection={!!showSeerSection}
            />
          </LazyRender>
        </Side>
      )}
    </SharedTourElement>
  );
}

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
