import {Fragment, useCallback, useEffect} from 'react';
import * as Sentry from '@sentry/react';
import {useQueryState} from 'nuqs';

import emptyStateImg from 'sentry-images/spot/feedback-empty-state.svg';

import {Button} from '@sentry/scraps/button';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Image} from '@sentry/scraps/image';

import {EmptyStateWarning} from 'sentry/components/emptyStateWarning';
import {useFeedbackOnboardingSidebarPanel} from 'sentry/components/feedback/useFeedbackOnboarding';
import {Panel} from 'sentry/components/panels/panel';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {pageFilterParsers} from 'sentry/utils/url/pageFilterParsers';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';

type Props = {issueTab?: boolean; projectIds?: string[]};

export function FeedbackEmptyState({projectIds, issueTab = false}: Props) {
  const {projects, initiallyLoaded} = useProjects();
  const loadingProjects = !initiallyLoaded;
  const organization = useOrganization();

  const selectedProjects = projectIds?.length
    ? projects.filter(({id}) => projectIds.includes(id))
    : projects;

  const hasAnyFeedback = selectedProjects.some(({hasUserReports}) => hasUserReports);
  const {activateSidebarIssueDetails} = useFeedbackOnboardingSidebarPanel();

  const [, setProject] = useQueryState('project', pageFilterParsers.project);
  const setProjId = useCallback(() => {
    setProject(projectIds?.[0] ? [projectIds[0]] : null, {history: 'push'});
  }, [projectIds, setProject]);

  useEffect(() => {
    if (issueTab) {
      setProjId();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, []);

  useEffect(() => {
    window.sentryEmbedCallback = function (embed) {
      // Mock the embed's submit xhr to always be successful
      // NOTE: this will not have errors if the form is empty
      embed.submit = function (_body: Record<string, unknown>) {
        // oxlint-disable-next-line react/todo
        this._submitInProgress = true;
        setTimeout(() => {
          // oxlint-disable-next-line react/todo
          this._submitInProgress = false;
          // oxlint-disable-next-line react/todo
          this.onSuccess();
        }, 500);
      };
    };

    if (!hasAnyFeedback) {
      // send to reload only due to higher event volume
      trackAnalytics('user_feedback.viewed', {
        organization,
        projects: projectIds?.join(',') || '',
      });
    }
    return () => {
      window.sentryEmbedCallback = null;
    };
  }, [hasAnyFeedback, organization, projectIds]);

  function trackAnalyticsInternal(eventKey: 'user_feedback.dialog_opened') {
    trackAnalytics(eventKey, {
      organization,
      projects: selectedProjects?.map(p => p.id).join(','),
    });
  }

  // Show no user reports if waiting for projects to load or if there is no feedback
  if (loadingProjects || hasAnyFeedback) {
    return (
      <EmptyStateWarning>
        <p>{t('Sorry, no user reports match your filters.')}</p>
      </EmptyStateWarning>
    );
  }

  // Show landing page after projects have loaded and it is confirmed no projects have feedback
  return (
    <Panel>
      <EmptyState
        padding="3xl"
        align="center"
        justify="center"
        illustration={
          <Image
            height="150px"
            width="auto"
            src={emptyStateImg}
            alt={t(
              'Illustration of a feedback form with thumbs-up and thumbs-down options in a browser window'
            )}
          />
        }
        title={t('What do users think?')}
        description={t(
          "You can't read minds. At least we hope not. Ask users for feedback on the impact of their crashes or bugs and you shall receive."
        )}
        action={
          <Fragment>
            <Button
              variant="primary"
              onClick={activateSidebarIssueDetails}
              analyticsEventName="Clicked Feedback Onboarding Setup - Issue Details"
              analyticsEventKey="feedback.issue-details-click-onboarding-setup"
            >
              {t('Set up now')}
            </Button>
            <Button
              onClick={() => {
                Sentry.showReportDialog({
                  // should never make it to the Sentry API, but just in case, use throwaway id
                  eventId: '00000000000000000000000000000000',
                });
                trackAnalyticsInternal('user_feedback.dialog_opened');
              }}
            >
              {t('See an example')}
            </Button>
          </Fragment>
        }
      />
    </Panel>
  );
}
