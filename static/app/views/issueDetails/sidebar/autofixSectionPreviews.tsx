import {IconSeer} from '@sentry/icons/seer';

import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';

import {
  type AutofixSection,
  isCodeChangesArtifact,
  isCodeChangesSection,
  isCodingAgentsSection,
  isPullRequestsArtifact,
  isPullRequestsSection,
  isRootCauseArtifact,
  isRootCauseSection,
  isSolutionArtifact,
  isSolutionSection,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import {
  CodeChangesPreview,
  CodingAgentPreview,
  PullRequestsPreview,
  RootCausePreview,
  SolutionPreview,
} from 'sentry/components/events/autofix/v3/autofixPreviews';
import {useOpenSingleRunChat} from 'sentry/components/events/autofix/v3/useToggleSingleRunChat';
import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {defined} from 'sentry/utils/defined';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {hasAutofixPage, makeSeerLocation} from 'sentry/views/issueDetails/autofix/utils';
import {Tab} from 'sentry/views/issueDetails/types';
import {useCurrentTab} from 'sentry/views/issueDetails/useGroupDetailsRoute';
import type {SeerExplorerRunId} from 'sentry/views/seerExplorer/types';

import {useOpenSeerDrawer} from './seerDrawer';

interface AutofixPreviewsProps {
  group: Group;
  project: Project;
  sections: AutofixSection[];
  referrer?: string;
  singleRunId?: SeerExplorerRunId;
}

export function AutofixPreviews({
  group,
  project,
  sections,
  referrer,
  singleRunId,
}: AutofixPreviewsProps) {
  const organization = useOrganization();
  const location = useLocation();
  const navigate = useNavigate();
  const openSingleRunChat = useOpenSingleRunChat();
  const hasRootCause =
    sections.findLast(isRootCauseSection)?.artifacts?.some(isRootCauseArtifact) ?? false;

  const hasSolution =
    sections.findLast(isSolutionSection)?.artifacts?.some(isSolutionArtifact) ?? false;

  const hasCodeChanges =
    sections.findLast(isCodeChangesSection)?.artifacts?.some(isCodeChangesArtifact) ??
    false;
  const hasPullRequests =
    sections.findLast(isPullRequestsSection)?.artifacts?.some(isPullRequestsArtifact) ??
    false;

  // Track autofix features analytics
  useRouteAnalyticsParams({
    has_root_cause: hasRootCause,
    has_solution: hasSolution,
    has_coded_solution: hasCodeChanges,
    has_pr: hasPullRequests,
    autofix_mode: 'explorer',
    autofix_referrer: referrer,
  });

  const {openSeerDrawer} = useOpenSeerDrawer({group, project});

  // On the autofix tab the full analysis is already open beside this sidebar,
  // so a button whose only job is to go there has nowhere to take you. The
  // previews above it stay, since they double as a table of contents.
  const isOnAutofixTab = useCurrentTab() === Tab.AUTOFIX;

  return (
    <Stack gap="xl">
      {sections.map(section => {
        // there should only be 1 section of each type
        if (isRootCauseSection(section)) {
          return <RootCausePreview key="root-cause" section={section} />;
        }

        if (isSolutionSection(section)) {
          return <SolutionPreview key="solution" section={section} />;
        }

        if (isCodeChangesSection(section)) {
          return <CodeChangesPreview key="code-changes" section={section} />;
        }

        if (isPullRequestsSection(section)) {
          return <PullRequestsPreview key="pull-requests" section={section} />;
        }

        if (isCodingAgentsSection(section)) {
          return <CodingAgentPreview key="coding-agent" section={section} />;
        }

        // TODO: maybe send a log?
        return null;
      })}
      {!isOnAutofixTab && (
        <Button
          size="md"
          icon={<IconSeer />}
          aria-label={t('Open Autofix')}
          variant="primary"
          onClick={
            defined(singleRunId)
              ? () => {
                  if (hasAutofixPage(organization)) {
                    navigate(
                      makeSeerLocation({
                        organization,
                        groupId: group.id,
                        query: location.query,
                      })
                    );
                  }
                  openSingleRunChat(singleRunId);
                }
              : openSeerDrawer
          }
          analyticsEventKey="issue_details.seer_opened"
          analyticsEventName="Issue Details: Seer Opened"
          analyticsParams={{
            group_id: group.id,
            has_streamlined_ui: true,
            autofix_exists: true,
            autofix_step_type: sections[sections.length - 1]?.step ?? null,
            has_root_cause: hasRootCause,
            has_solution: hasSolution,
            has_coded_solution: hasCodeChanges,
            has_pr: hasPullRequests,
            mode: 'explorer',
            referrer,
          }}
        >
          {t('Open Autofix')}
        </Button>
      )}
    </Stack>
  );
}
