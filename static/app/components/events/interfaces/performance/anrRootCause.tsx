import {Fragment, useEffect} from 'react';
import styled from '@emotion/styled';

import {Link} from '@sentry/scraps/link';

import {analyzeFramesForRootCause} from 'sentry/components/events/interfaces/analyzeFrames';
import {NoStackTraceMessage} from 'sentry/components/events/interfaces/noStackTraceMessage';
import {
  getEventTimestampInSeconds,
  getThreadById,
  inferPlatform,
} from 'sentry/components/events/interfaces/utils';
import {FoldSection} from 'sentry/components/foldSection/foldSection';
import {SectionKey} from 'sentry/components/foldSection/sectionKey';
import {ShortId} from 'sentry/components/group/inboxBadges/shortId';
import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {extractSelectionParameters} from 'sentry/components/pageFilters/parse';
import {FrameContent} from 'sentry/components/stackTrace/frame/frameContent';
import {IssueFrameActions} from 'sentry/components/stackTrace/issueStackTrace/issueFrameActions';
import {getThreadStacktrace} from 'sentry/components/stackTrace/issueThreadStackTrace/threadSelector/getThreadStacktrace';
import {StackTraceViewStateProvider} from 'sentry/components/stackTrace/stackTraceContext';
import {StackTraceFrames} from 'sentry/components/stackTrace/stackTraceFrames';
import {StackTraceProvider} from 'sentry/components/stackTrace/stackTraceProvider';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {defined} from 'sentry/utils/defined';
import {useLocation} from 'sentry/utils/useLocation';
import {useProjects} from 'sentry/utils/useProjects';
import {useIssuesTraceTree} from 'sentry/views/performance/traceDetails/traceApi/useIssuesTraceTree';
import {useTrace} from 'sentry/views/performance/traceDetails/traceApi/useTrace';
import {useTraceStateAnalytics} from 'sentry/views/performance/traceDetails/useTraceStateAnalytics';

enum AnrRootCauseAllowlist {
  PERFORMANCE_FILE_IO_MAIN_THREAD_GROUP_TYPE = 1008,
  PERFORMANCE_DB_MAIN_THREAD_GROUP_TYPE = 1013,
}

interface Props {
  event: Event;
  organization: Organization;
}

export function AnrRootCause({event, organization}: Props) {
  const traceSlug = event.contexts.trace?.trace_id ?? '';
  const location = useLocation();

  const trace = useTrace({
    timestamp: getEventTimestampInSeconds(event),
    traceSlug,
    limit: 10000,
  });
  const tree = useIssuesTraceTree({trace, replay: null});
  useTraceStateAnalytics({
    trace,
    organization,
    traceTreeSource: 'issue_details_anr_root_cause',
    tree,
  });

  const traceNode = tree.root.children[0];

  const {projects} = useProjects();

  const anrCulprit = analyzeFramesForRootCause(event);

  useEffect(() => {
    if (!anrCulprit?.culprit) {
      return;
    }

    trackAnalytics('issue_group_details.anr_root_cause_detected', {
      organization,
      group: event?.groupID,
      culprit: typeof anrCulprit?.culprit === 'string' ? anrCulprit?.culprit : 'lock',
    });
  }, [anrCulprit, organization, event?.groupID]);

  if (tree.type === 'loading' || tree.type === 'error') {
    return null;
  }

  const occurrences = Array.from(traceNode?.occurrences ?? []);
  const noPerfIssueOnTrace = occurrences.length === 0;

  if (noPerfIssueOnTrace && !anrCulprit) {
    return null;
  }

  const potentialAnrRootCause = occurrences.filter(issue => {
    const issueType = 'type' in issue ? issue.type : issue.issue_type;
    return Object.values(AnrRootCauseAllowlist).includes(issueType);
  });

  function renderAnrCulprit() {
    if (!defined(anrCulprit)) {
      return;
    }

    if (typeof anrCulprit.culprit === 'string') {
      return <Fragment>{anrCulprit.resources}</Fragment>;
    }

    const {address, thread_id} = anrCulprit.culprit;
    if (!defined(thread_id)) {
      return <Fragment>{anrCulprit.resources}</Fragment>;
    }

    const culpritThread = getThreadById(event, thread_id);
    const stackTrace = getThreadStacktrace(false, culpritThread);
    const platform = inferPlatform(event, culpritThread);

    return (
      <Fragment>
        {anrCulprit?.resources}
        <StackTraceWrapper>
          {defined(stackTrace) ? (
            <StackTraceViewStateProvider defaultView="full" platform={platform}>
              <StackTraceProvider
                stacktrace={stackTrace}
                event={event}
                platform={platform}
                thread={culpritThread}
                lockAddress={address ?? undefined}
              >
                <StackTraceFrames
                  frameActionsComponent={IssueFrameActions}
                  frameContextComponent={FrameContent}
                />
              </StackTraceProvider>
            </StackTraceViewStateProvider>
          ) : (
            <NoStackTraceMessage />
          )}
        </StackTraceWrapper>
      </Fragment>
    );
  }

  return (
    <FoldSection
      sectionKey={SectionKey.SUSPECT_ROOT_CAUSE}
      title={t('Suspect Root Cause')}
    >
      {potentialAnrRootCause?.map(occurence => {
        const project = projects.find(p => p.id === occurence.project_id.toString());
        const isEAPOccurence = 'description' in occurence;
        const title = isEAPOccurence ? occurence.description : occurence.title;
        const shortId = isEAPOccurence ? occurence.short_id : occurence.issue_short_id;
        return (
          <IssueSummary key={occurence.issue_id}>
            <Title>
              <TitleWithLink
                to={{
                  pathname: `/organizations/${organization.id}/issues/${occurence.issue_id}/${
                    occurence.event_id ? `events/${occurence.event_id}/` : ''
                  }`,
                  query: extractSelectionParameters(location.query),
                }}
              >
                {title}
                <Fragment>
                  <Spacer />
                  <Subtitle title={occurence.culprit}>{occurence.culprit}</Subtitle>
                </Fragment>
              </TitleWithLink>
            </Title>
            {shortId && (
              <ShortId
                shortId={shortId}
                avatar={
                  project && <ProjectBadge project={project} hideName avatarSize={12} />
                }
              />
            )}
          </IssueSummary>
        );
      })}
      {renderAnrCulprit()}
    </FoldSection>
  );
}

const IssueSummary = styled('div')`
  padding-bottom: ${p => p.theme.space.xl};
`;

/**
 * &nbsp; is used instead of margin/padding to split title and subtitle
 * into 2 separate text nodes on the HTML AST. This allows the
 * title to be highlighted without spilling over to the subtitle.
 */
function Spacer() {
  return <span style={{display: 'inline-block', width: 10}}>&nbsp;</span>;
}

const Subtitle = styled('div')`
  font-size: ${p => p.theme.font.size.sm};
  font-weight: ${p => p.theme.font.weight.sans.regular};
  color: ${p => p.theme.tokens.content.secondary};
`;

const TitleWithLink = styled(Link)`
  display: flex;
  font-weight: ${p => p.theme.font.weight.sans.medium};
`;

const Title = styled('div')`
  line-height: ${p => p.theme.font.lineHeight.compressed};
  margin-bottom: ${p => p.theme.space.xs};
`;

const StackTraceWrapper = styled('div')`
  margin-top: ${p => p.theme.space.xl};
`;
