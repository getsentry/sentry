import {Container} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {EventUserFeedback} from 'sentry/components/events/userFeedback';
import {IssueStackTrace} from 'sentry/components/stackTrace/issueStackTrace';
import {IssueThreadStackTrace} from 'sentry/components/stackTrace/issueThreadStackTrace';
import {t} from 'sentry/locale';
import type {Entry, Event} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {SharedViewOrganization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {FoldSection} from 'sentry/views/issueDetails/foldSection';
import {Csp} from 'sentry/views/issueDetails/groupEventDetails/csp';
import {EventEvidence} from 'sentry/views/issueDetails/groupEventDetails/eventEvidence';
import {Message} from 'sentry/views/issueDetails/groupEventDetails/message';
import {EventPackageData} from 'sentry/views/issueDetails/groupEventDetails/packageData';
import {Request} from 'sentry/views/issueDetails/groupEventDetails/request';
import {Template} from 'sentry/views/issueDetails/groupEventDetails/template';

interface Props {
  event: Event | undefined;
  group: Group;
  organization: SharedViewOrganization;
  project: Project;
}

export function SharedEventContent({organization, project, event, group}: Props) {
  if (!event) {
    return (
      <Container padding="xl 3xl">
        <Heading as="h3">{t('Latest Event Not Available')}</Heading>
      </Container>
    );
  }

  const userReport = event.userReport;

  return (
    <div>
      {userReport && (
        <ErrorBoundary mini>
          <FoldSection sectionKey={SectionKey.USER_FEEDBACK} title={t('User Feedback')}>
            <EventUserFeedback
              report={userReport}
              eventLink={`/organizations/${organization.slug}/issues/${group.id}/events/${userReport.eventID}/?referrer=user-feedback`}
            />
          </FoldSection>
        </ErrorBoundary>
      )}
      <ErrorBoundary mini>
        <EventEvidence event={event} project={project} />
      </ErrorBoundary>
      {Array.isArray(event.entries) &&
        event.entries.map((entry, entryIdx) => (
          <ErrorBoundary key={entryIdx} mini>
            <SharedEventEntry entry={entry} event={event} />
          </ErrorBoundary>
        ))}
      <ErrorBoundary mini>
        <EventPackageData event={event} />
      </ErrorBoundary>
    </div>
  );
}

function SharedEventEntry({entry, event}: {entry: Entry; event: Event}) {
  switch (entry.type) {
    case EntryType.EXCEPTION:
      return <IssueStackTrace isShared event={event} values={entry.data.values ?? []} />;
    case EntryType.MESSAGE:
      return <Message event={event} data={entry.data} />;
    case EntryType.REQUEST:
      return <Request event={event} data={entry.data} />;
    case EntryType.STACKTRACE:
      return <IssueStackTrace isShared event={event} stacktrace={entry.data} />;
    case EntryType.TEMPLATE:
      return <Template event={event} data={entry.data} />;
    case EntryType.CSP:
      return <Csp event={event} data={entry.data} />;
    case EntryType.THREADS:
      return <IssueThreadStackTrace isShared event={event} data={entry.data} />;
    // DEBUGMETA and SPANS are intentionally omitted — not shown in shared views.
    // BREADCRUMBS are filtered out by SharedEventSerializer on the backend.
    default:
      return null;
  }
}
