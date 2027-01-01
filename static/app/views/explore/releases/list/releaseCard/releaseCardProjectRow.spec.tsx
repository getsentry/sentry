import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ReleaseProjectFixture} from 'sentry-fixture/releaseProject';
import {SessionStatusCountByReleaseInPeriodFixture} from 'sentry-fixture/sessions';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {Table} from '@sentry/scraps/table';

import {ReleasesDisplayOption} from 'sentry/views/explore/releases/list/releasesDisplayOptions';
import {ReleasesRequest} from 'sentry/views/explore/releases/list/releasesRequest';

import {ReleaseCardProjectRow} from './releaseCardProjectRow';

const organization = OrganizationFixture();
const project = ReleaseProjectFixture({newGroups: 5});
const release = '1.0.0';
const selection = {
  projects: [project.id],
  environments: [],
  datetime: {period: '14d', start: null, end: null, utc: false},
};

function ExampleReleaseCardProjectRow() {
  return (
    <ReleasesRequest
      releases={[release]}
      organization={organization}
      display={[ReleasesDisplayOption.SESSIONS]}
      selection={selection}
    >
      {({getHealthData, isHealthLoading}) => (
        <Table aria-label="Projects">
          <ReleaseCardProjectRow
            activeDisplay={ReleasesDisplayOption.SESSIONS}
            getHealthData={getHealthData}
            index={0}
            isTopRelease={false}
            location={LocationFixture()}
            organization={organization}
            project={project}
            releaseVersion={release}
            showPlaceholders={isHealthLoading}
            showReleaseAdoptionStages={false}
          />
        </Table>
      )}
    </ReleasesRequest>
  );
}

describe('ReleaseCardProjectRow', () => {
  function mockSessionStatusCounts(counts: Record<string, number>) {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: {...SessionStatusCountByReleaseInPeriodFixture(), groups: []},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: {
        ...SessionStatusCountByReleaseInPeriodFixture(),
        groups: Object.entries(counts).map(([status, count]) => ({
          by: {project: project.id, release, 'session.status': status},
          totals: {'sum(session)': count},
          series: {'sum(session)': [count]},
        })),
      },
      match: [
        MockApiClient.matchQuery({groupBy: ['project', 'release', 'session.status']}),
      ],
    });
  }

  it('explains the crash count out of the sessions in the date range', async () => {
    mockSessionStatusCounts({
      healthy: 7,
      errored: 2,
      crashed: 1,
      abnormal: 0,
      unhandled: 2,
    });
    render(<ExampleReleaseCardProjectRow />, {organization});

    await userEvent.hover(await screen.findByRole('link', {name: '1'}));

    expect(
      await screen.findByText(
        '1 of 10 sessions crashed in this date range. Opens unhandled issues.'
      )
    ).toBeInTheDocument();
  });

  it('uses the singular for a single session', async () => {
    mockSessionStatusCounts({healthy: 1, errored: 0, crashed: 0, abnormal: 0});
    render(<ExampleReleaseCardProjectRow />, {organization});

    await userEvent.hover(await screen.findByRole('link', {name: '0'}));

    expect(
      await screen.findByText(
        '0 of 1 session crashed in this date range. Opens unhandled issues.'
      )
    ).toBeInTheDocument();
  });
});
