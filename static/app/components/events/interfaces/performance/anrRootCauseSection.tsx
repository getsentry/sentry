import type {Event} from 'sentry/types/event';
import type {Organization} from 'sentry/types/organization';
import {DEFAULT_TRACE_VIEW_PREFERENCES} from 'sentry/views/performance/traceDetails/traceState/tracePreferences';
import {TraceStateProvider} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';

import {AnrRootCause} from './anrRootCause';
import {TRACE_WATERFALL_PREFERENCES_KEY} from './utils';

interface AnrRootCauseSectionProps {
  event: Event;
  organization: Organization;
}

export function AnrRootCauseSection({event, organization}: AnrRootCauseSectionProps) {
  return (
    <TraceStateProvider
      initialPreferences={DEFAULT_TRACE_VIEW_PREFERENCES}
      preferencesStorageKey={TRACE_WATERFALL_PREFERENCES_KEY}
    >
      <AnrRootCause event={event} organization={organization} />
    </TraceStateProvider>
  );
}
