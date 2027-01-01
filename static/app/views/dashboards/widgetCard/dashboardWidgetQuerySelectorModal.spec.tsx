import {initializeOrg} from 'sentry-test/initializeOrg';
import {render, screen} from 'sentry-test/reactTestingLibrary';

import type {Organization} from 'sentry/types/organization';
import type {Widget} from 'sentry/views/dashboards/types';
import {DisplayType} from 'sentry/views/dashboards/types';

import {DashboardWidgetQuerySelectorModal} from './dashboardWidgetQuerySelectorModal';

const stubEl: any = (props: any) => <div>{props.children}</div>;

function ExampleQuerySelectorModal({
  organization,
  widget,
}: {
  organization: Organization;
  widget: Widget;
}) {
  return (
    <DashboardWidgetQuerySelectorModal
      Header={stubEl}
      Footer={stubEl}
      Body={stubEl}
      closeModal={() => {}}
      organization={organization}
      widget={widget}
      dashboardFilters={undefined}
    />
  );
}

describe('Modals -> AddDashboardWidgetModal', () => {
  const initialData = initializeOrg({
    organization: {features: ['discover-query']},
    projects: [],
  });
  let mockQuery!: Widget['queries'][number];
  let mockWidget!: Widget;

  beforeEach(() => {
    mockQuery = {
      conditions: 'title:/organizations/:orgId/insights/summary/',
      fields: ['count()', 'failure_count()'],
      aggregates: ['count()', 'failure_count()'],
      columns: [],
      name: 'Query Name',
      orderby: '',
    };

    mockWidget = {
      title: 'Test Widget',
      displayType: DisplayType.AREA,
      interval: '5m',
      queries: [mockQuery],
    };
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/widgets/',
      method: 'POST',
      statusCode: 200,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/eventsv2/',
      body: {data: [{'event.type': 'error'}], meta: {'event.type': 'string'}},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/recent-searches/',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [{id: '1', title: 'Test Dashboard'}],
    });
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('renders a single query selection when the widget only has one query', () => {
    render(
      <ExampleQuerySelectorModal
        organization={initialData.organization}
        widget={mockWidget}
      />
    );

    expect(
      screen.getByDisplayValue('title:/organizations/:orgId/insights/summary/')
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Open in Explore'})).toBeInTheDocument();
  });

  it('renders a multiple query selections when the widget only has multiple queries', () => {
    mockWidget.queries.push({
      ...mockQuery,
      conditions: 'title:/organizations/:orgId/performance/',
    });
    mockWidget.queries.push({...mockQuery, conditions: 'title:/organizations/:orgId/'});
    render(
      <ExampleQuerySelectorModal
        organization={initialData.organization}
        widget={mockWidget}
      />
    );
    const queryFields = screen.getAllByRole('textbox');
    expect(queryFields).toHaveLength(3);

    expect(
      screen.getByDisplayValue('title:/organizations/:orgId/insights/summary/')
    ).toBeInTheDocument();
    expect(
      screen.getByDisplayValue('title:/organizations/:orgId/performance/')
    ).toBeInTheDocument();
    expect(screen.getByDisplayValue('title:/organizations/:orgId/')).toBeInTheDocument();
  });

  it('links user to the query in discover when a query is selected from the modal', () => {
    render(
      <ExampleQuerySelectorModal
        organization={initialData.organization}
        widget={mockWidget}
      />
    );
    expect(screen.getByRole('link')).toHaveAttribute(
      'href',
      '/organizations/org-slug/explore/errors/results/?field=count%28%29&field=failure_count%28%29&name=Test%20Widget&project=&query=title%3A%2Forganizations%2F%3AorgId%2Finsights%2Fsummary%2F&statsPeriod=14d&yAxis=count%28%29&yAxis=failure_count%28%29'
    );
  });
});
