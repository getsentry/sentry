import {Fragment, useState} from 'react';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

import * as Storybook from 'sentry/stories';
import type {Event} from 'sentry/types/event';
import type {Group, GroupOpenPeriod} from 'sentry/types/group';
import {safeParseQueryKey} from 'sentry/utils/api/apiQueryKey';
import {OrganizationContext} from 'sentry/utils/organizationContext';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  InvestigationDetailFixture,
  InvestigationWorkflowReportFixture,
} from 'sentry/views/investigations/fixtures';
import type {
  InvestigationDetail,
  WorkflowReport,
} from 'sentry/views/investigations/types';

import {MetricIssueSeerInvestigationSection} from './metricDetectorTriggeredSection';

const INVESTIGATION_ID = '4567';

const openPeriod: GroupOpenPeriod = {
  id: '1',
  groupId: '1',
  shortId: 'PROJ-1',
  start: '2026-09-30T10:00:00Z',
  end: null,
  duration: '1h',
  isOpen: true,
  lastChecked: '2026-09-30T11:00:00Z',
  activities: [],
};

// The section only reads the ids off these.
const group = {id: '1'} as Group;
const event = {eventID: 'event-1'} as Event;

/**
 * Answers every request the section makes from fixtures, polls included, so the
 * story never reaches the API. Per-query options outrank client defaults, which
 * is why this replaces `queryFn` after defaulting rather than setting a default.
 */
class FixtureQueryClient extends QueryClient {
  investigation: InvestigationDetail;

  constructor(investigation: InvestigationDetail) {
    super({defaultOptions: {queries: {retry: false}}});
    this.investigation = investigation;
  }

  respond(url: string): unknown {
    if (url.endsWith('/open-periods/')) {
      return [openPeriod];
    }
    if (url.endsWith('/investigations/candidates/')) {
      return {
        items: [{status: 'investigate', workflowInvestigationId: INVESTIGATION_ID}],
      };
    }
    return this.investigation;
  }

  override defaultQueryOptions: QueryClient['defaultQueryOptions'] = options => {
    const defaulted = super.defaultQueryOptions(options);
    const url = safeParseQueryKey(defaulted.queryKey)?.url ?? '';
    const queryFn = () => Promise.resolve({json: this.respond(url), headers: {}});
    // Each fixture matches the response type of the query that asked for it.
    return {...defaulted, queryFn: queryFn as never};
  };
}

function SectionWithFixtures({investigation}: {investigation: InvestigationDetail}) {
  const organization = useOrganization();
  const [queryClient] = useState(() => new FixtureQueryClient(investigation));

  return (
    <OrganizationContext.Provider value={{...organization, openMembership: true}}>
      <QueryClientProvider client={queryClient}>
        <MetricIssueSeerInvestigationSection group={group} event={event} />
      </QueryClientProvider>
    </OrganizationContext.Provider>
  );
}

function withRun(workflowReport: Partial<WorkflowReport>) {
  return InvestigationDetailFixture({
    id: INVESTIGATION_ID,
    blocks: [],
    workflowReport: InvestigationWorkflowReportFixture({
      active: true,
      status: 'running',
      ...workflowReport,
    }),
  });
}

export default Storybook.story('Metric issue — Seer investigation section', story => {
  story('While the investigation is running', () => (
    <Fragment>
      <p>
        A metric issue's Seer Investigation section shows where a launched run has got to,
        using the same status line as the investigation page.
      </p>
      <Storybook.Demo direction="column" align="stretch" maxHeight="none">
        <SectionWithFixtures
          investigation={withRun({phase: 'broad_scan', hypotheses: []})}
        />
      </Storybook.Demo>
      <Storybook.Demo direction="column" align="stretch" maxHeight="none">
        <SectionWithFixtures investigation={withRun({phase: 'investigating'})} />
      </Storybook.Demo>
    </Fragment>
  ));

  story('With tool calls', () => (
    <Fragment>
      <p>
        The status line carries the calls behind the current phase, drawn exactly as on
        the investigation page: the latest call on its own line, and, once there is
        history behind it, as the toggle for the earlier calls.
      </p>
      <Storybook.Demo direction="column" align="stretch" maxHeight="none">
        <SectionWithFixtures
          investigation={withRun({
            phase: 'broad_scan',
            hypotheses: [],
            currentActivity: [
              {
                id: 'scan-1',
                kind: 'tool',
                status: 'running',
                title: 'Querying spans for the breached transaction',
              },
            ],
          })}
        />
      </Storybook.Demo>
      <Storybook.Demo direction="column" align="stretch" maxHeight="none">
        <SectionWithFixtures
          investigation={withRun({
            phase: 'broad_scan',
            hypotheses: [],
            currentActivity: [
              {
                id: 'scan-1',
                kind: 'tool',
                status: 'completed',
                title: 'Listing project releases',
              },
              {
                id: 'scan-2',
                kind: 'api',
                status: 'failed',
                title: 'Fetched deploy history',
              },
              {
                id: 'scan-3',
                kind: 'tool',
                status: 'running',
                title: 'Querying spans for the breached transaction',
              },
            ],
          })}
        />
      </Storybook.Demo>
    </Fragment>
  ));

  story('When the run stopped', () => (
    <Fragment>
      <p>
        Only a run that needs more information asks anything of the viewer, so it is the
        one state shown in the warning colour.
      </p>
      <Storybook.Demo direction="column" align="stretch" maxHeight="none">
        <SectionWithFixtures
          investigation={withRun({phase: 'workflow', status: 'awaiting_input'})}
        />
      </Storybook.Demo>
      <Storybook.Demo direction="column" align="stretch" maxHeight="none">
        <SectionWithFixtures
          investigation={withRun({
            active: false,
            phase: 'failed',
            status: 'failed',
            error: 'The metric query timed out.',
          })}
        />
      </Storybook.Demo>
      <Storybook.Demo direction="column" align="stretch" maxHeight="none">
        <SectionWithFixtures
          investigation={withRun({
            active: false,
            phase: 'cancelled',
            status: 'cancelled',
          })}
        />
      </Storybook.Demo>
    </Fragment>
  ));

  story('Once the report is ready', () => (
    <Storybook.Demo direction="column" align="stretch" maxHeight="none">
      <SectionWithFixtures
        investigation={withRun({active: false, phase: 'completed', status: 'succeeded'})}
      />
    </Storybook.Demo>
  ));
});
