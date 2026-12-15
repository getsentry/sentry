import type {ReactNode} from 'react';
import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {resetMockDate, setMockDate} from 'sentry-test/utils';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import {EventView} from 'sentry/utils/discover/eventView';
import {SpansQueryParamsProvider} from 'sentry/views/explore/spans/spansQueryParamsProvider';

import {FieldRenderer} from './fieldRenderer';

const mockedEventData = {
  id: 'spanId',
  project: 'project-1',
  timestamp: '2024-10-03T10:15:00',
  trace: 'traceId',
  'span.op': 'test_op',
  'transaction.id': 'transactionId',
  'transaction.span_id': 'transactionSpanId',
  'span.description': 'GET /foo',
  'span.name': 'HTTP GET /foo',
  transaction: 'GET /foo',
};

function Wrapper({children}: {children: ReactNode}) {
  return <SpansQueryParamsProvider>{children}</SpansQueryParamsProvider>;
}

describe('FieldRenderer tests', () => {
  const organization = OrganizationFixture();

  const location = LocationFixture({
    query: {
      id: '42',
      name: 'best query',
      field: [
        'id',
        'timestamp',
        'trace',
        'span.op',
        'transaction.id',
        'span.description',
        'span.name',
      ],
    },
  });

  const eventView = EventView.fromLocation(location);

  beforeEach(() => {
    const mockTimestamp = new Date('2024-10-06T00:00:00').getTime();
    setMockDate(mockTimestamp);

    const projects = [
      ProjectFixture({
        id: '1',
        slug: 'project-1',
        name: 'Project 1',
        platform: 'javascript',
      }),
    ];
    ProjectsStore.loadInitialData(projects);
  });

  afterEach(() => {
    jest.restoreAllMocks();
    resetMockDate();
  });

  it('renders span.op', () => {
    render(
      <Wrapper>
        <FieldRenderer
          column={eventView.getColumns()[3]}
          data={mockedEventData}
          meta={{}}
        />
      </Wrapper>,
      {organization}
    );

    expect(screen.getByText('test_op')).toBeInTheDocument();
  });

  it('opens cell actions from the ellipsis button and filters by the value', async () => {
    const {router} = render(
      <Wrapper>
        <FieldRenderer
          column={eventView.getColumns()[3]}
          data={mockedEventData}
          meta={{}}
        />
      </Wrapper>,
      {organization}
    );

    await userEvent.click(screen.getByText('test_op'));
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    const actions = screen.getByRole('button', {name: 'Actions'});
    expect(actions).not.toHaveTextContent('test_op');
    await userEvent.click(actions);
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Add to filter'}));

    expect(router.location.query.query).toBe('span.op:test_op');
  });

  it('supports opening cell actions with the keyboard', async () => {
    render(
      <Wrapper>
        <FieldRenderer
          column={eventView.getColumns()[3]}
          data={mockedEventData}
          meta={{}}
        />
      </Wrapper>,
      {organization}
    );

    await userEvent.tab();
    expect(screen.getByRole('button', {name: 'Actions'})).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    expect(
      screen.getByRole('menuitemradio', {name: 'Add to filter'})
    ).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  describe('span timestamp is less than 30 days', () => {
    it('renders span id link to trace view', () => {
      render(
        <Wrapper>
          <FieldRenderer
            column={eventView.getColumns()[0]}
            data={mockedEventData}
            meta={{}}
          />
        </Wrapper>,
        {organization}
      );

      expect(screen.getByText('spanId')).toBeInTheDocument();
      expect(screen.getByRole('link')).toHaveAttribute(
        'href',
        '/organizations/org-slug/explore/traces/trace/traceId/?node=span-spanId&source=traces&statsPeriod=14d&targetId=transactionSpanId&timestamp=1727964900'
      );
    });
  });

  describe('span timestamp is greater than 30 days', () => {
    beforeEach(() => {
      setMockDate(new Date('2025-10-06T00:00:00').getTime());
    });

    afterEach(() => {
      resetMockDate();
    });

    it('renders span id link to similar spans', async () => {
      render(
        <Wrapper>
          <FieldRenderer
            column={eventView.getColumns()[0]}
            data={mockedEventData}
            meta={{}}
          />
        </Wrapper>,
        {organization}
      );

      expect(screen.getByText('spanId')).toBeInTheDocument();
      expect(screen.queryByRole('link')).not.toBeInTheDocument();

      await userEvent.hover(screen.getByText('spanId'));
      expect(await screen.findByText(/Span is older than 30 days/)).toBeInTheDocument();

      const queryString = encodeURIComponent(
        'span.name:"HTTP GET /foo" span.description:"GET /foo"'
      );
      expect(await screen.findByRole('link')).toHaveAttribute(
        'href',
        `/organizations/org-slug/explore/traces/?mode=samples&project=1&query=${queryString}&referrer=partial-trace&statsPeriod=24h`
      );
    });

    it('keeps the current fields, sort, and aggregates in the similar spans link', async () => {
      render(
        <Wrapper>
          <FieldRenderer
            column={eventView.getColumns()[0]}
            data={mockedEventData}
            meta={{}}
            similarEventsQueryParams={{
              query: 'span.op:http.server',
              field: ['id', 'span.duration'],
              sort: ['-span.duration', 'timestamp'],
              aggregateField: [{groupBy: 'span.op'}],
            }}
          />
        </Wrapper>,
        {organization}
      );

      await userEvent.hover(screen.getByText('spanId'));

      const href = (await screen.findByRole('link')).getAttribute('href')!;
      const params = new URL(href, 'https://sentry.io').searchParams;
      expect(params.get('query')).toBe(
        'span.name:"HTTP GET /foo" span.description:"GET /foo"'
      );
      expect(params.getAll('field')).toEqual(['id', 'span.duration']);
      expect(params.getAll('sort')).toEqual(['-span.duration', 'timestamp']);
      expect(params.getAll('aggregateField')).toEqual([
        JSON.stringify({groupBy: 'span.op'}),
      ]);
      expect(params.get('statsPeriod')).toBe('24h');
    });

    it('falls back to the current query when the span has no name or description', async () => {
      const {
        'span.name': _name,
        'span.description': _description,
        ...data
      } = mockedEventData;

      render(
        <Wrapper>
          <FieldRenderer
            column={eventView.getColumns()[0]}
            data={data}
            meta={{}}
            similarEventsQueryParams={{query: 'span.op:http.server'}}
          />
        </Wrapper>,
        {organization}
      );

      await userEvent.hover(screen.getByText('spanId'));

      const href = (await screen.findByRole('link')).getAttribute('href')!;
      expect(new URL(href, 'https://sentry.io').searchParams.get('query')).toBe(
        '( span.op:http.server )'
      );
    });

    it('keeps the transaction filter outside an OR in the fallback query', async () => {
      const {
        'span.name': _name,
        'span.description': _description,
        ...data
      } = mockedEventData;

      render(
        <Wrapper>
          <FieldRenderer
            column={eventView.getColumns()[4]}
            data={data}
            meta={{}}
            similarEventsQueryParams={{query: 'span.op:http.server OR span.op:db'}}
          />
        </Wrapper>,
        {organization}
      );

      await userEvent.hover(screen.getByText('transactionId'));

      const href = (await screen.findByRole('link')).getAttribute('href')!;
      expect(new URL(href, 'https://sentry.io').searchParams.get('query')).toBe(
        '( span.op:http.server OR span.op:db ) is_transaction:true'
      );
    });
  });

  describe('transaction timestamp is less than 30 days', () => {
    it('renders transaction id link to trace view', () => {
      render(
        <Wrapper>
          <FieldRenderer
            column={eventView.getColumns()[4]}
            data={mockedEventData}
            meta={{}}
          />
        </Wrapper>,
        {organization}
      );

      expect(screen.getByText('transactionId')).toBeInTheDocument();
      expect(screen.getByRole('link')).toHaveAttribute(
        'href',
        '/organizations/org-slug/explore/traces/trace/traceId/?source=traces&statsPeriod=14d&targetId=transactionSpanId&timestamp=1727964900'
      );
    });
  });

  describe('transaction timestamp is greater than 30 days', () => {
    beforeEach(() => {
      setMockDate(new Date('2025-10-06T00:00:00').getTime());
    });

    afterEach(() => {
      resetMockDate();
    });

    it('renders transaction id link to similar transactions', async () => {
      render(
        <Wrapper>
          <FieldRenderer
            column={eventView.getColumns()[4]}
            data={mockedEventData}
            meta={{}}
          />
        </Wrapper>,
        {organization}
      );

      expect(screen.getByText('transactionId')).toBeInTheDocument();
      expect(screen.queryByRole('link')).not.toBeInTheDocument();

      await userEvent.hover(screen.getByText('transactionId'));
      expect(await screen.findByText(/Span is older than 30 days/)).toBeInTheDocument();

      const queryString = encodeURIComponent(
        'is_transaction:true span.name:"HTTP GET /foo" span.description:"GET /foo"'
      );
      expect(await screen.findByRole('link')).toHaveAttribute(
        'href',
        `/organizations/org-slug/explore/traces/?mode=samples&project=1&query=${queryString}&referrer=partial-trace&statsPeriod=24h`
      );
    });
  });

  describe('trace timestamp is less than 30 days', () => {
    it('allows direct trace navigation without a duplicate menu action', async () => {
      const {router} = render(
        <Wrapper>
          <FieldRenderer
            column={eventView.getColumns()[2]}
            data={mockedEventData}
            meta={{}}
          />
        </Wrapper>,
        {organization}
      );

      const traceLink = screen.getByRole('link', {name: 'traceId'});
      await userEvent.click(screen.getByRole('button', {name: 'Actions'}));
      expect(
        screen.queryByRole('menuitemradio', {name: 'Open trace'})
      ).not.toBeInTheDocument();
      await userEvent.keyboard('{Escape}');

      await userEvent.click(traceLink);
      expect(router.location.pathname).toBe(
        '/organizations/org-slug/explore/traces/trace/traceId/'
      );
      expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    });

    it('renders trace id link to trace view', () => {
      render(
        <Wrapper>
          <FieldRenderer
            column={eventView.getColumns()[2]}
            data={mockedEventData}
            meta={{}}
          />
        </Wrapper>,
        {organization}
      );

      expect(screen.getByText('traceId')).toBeInTheDocument();
      expect(screen.getByRole('link')).toHaveAttribute(
        'href',
        '/organizations/org-slug/explore/traces/trace/traceId/?source=traces&statsPeriod=14d&timestamp=1727964900'
      );
    });
  });

  describe('trace timestamp is greater than 30 days', () => {
    beforeEach(() => {
      setMockDate(new Date('2025-10-06T00:00:00').getTime());
    });

    afterEach(() => {
      resetMockDate();
    });

    it('renders trace id link to trace view', async () => {
      render(
        <Wrapper>
          <FieldRenderer
            column={eventView.getColumns()[2]}
            data={mockedEventData}
            meta={{}}
          />
        </Wrapper>,
        {organization}
      );

      expect(screen.getByText('traceId')).toBeInTheDocument();
      expect(screen.queryByRole('link')).not.toBeInTheDocument();

      await userEvent.hover(screen.getByText('traceId'));
      expect(await screen.findByText(/Trace is older than 30 days/)).toBeInTheDocument();

      const queryString = encodeURIComponent(
        'span.name:"HTTP GET /foo" span.description:"GET /foo"'
      );
      expect(await screen.findByRole('link')).toHaveAttribute(
        'href',
        `/organizations/org-slug/explore/traces/?mode=samples&project=1&query=${queryString}&referrer=partial-trace&statsPeriod=24h&table=trace`
      );
    });
  });

  it('renders timestamp', () => {
    render(
      <Wrapper>
        <FieldRenderer
          column={eventView.getColumns()[1]}
          data={mockedEventData}
          meta={{}}
        />
      </Wrapper>,
      {organization}
    );

    expect(screen.getByRole('time')).toBeInTheDocument();
    expect(screen.getByText('3d ago')).toBeInTheDocument();
  });

  it('renders description without project badge', () => {
    render(
      <Wrapper>
        <FieldRenderer
          column={eventView.getColumns()[5]}
          data={mockedEventData}
          meta={{}}
        />
      </Wrapper>,
      {organization}
    );
    expect(screen.queryByTestId('platform-icon-javascript')).not.toBeInTheDocument();
  });

  it('renders name with project badge', () => {
    render(
      <Wrapper>
        <FieldRenderer
          column={eventView.getColumns()[6]}
          data={mockedEventData}
          meta={{}}
        />
      </Wrapper>,
      {organization}
    );
    expect(screen.getByTestId('platform-icon-javascript')).toBeInTheDocument();
  });

  it.each([
    ['span.name', 6],
    ['span.description', 5],
  ])(
    'renders wildcard URL %s as plain text without anchor or link actions',
    async (field, columnIndex) => {
      const wildcardUrl = 'http://*/v1/api/auth/register';
      render(
        <Wrapper>
          <FieldRenderer
            column={eventView.getColumns()[columnIndex]}
            data={{...mockedEventData, [field]: wildcardUrl}}
            meta={{}}
          />
        </Wrapper>,
        {organization}
      );

      expect(screen.getByText(wildcardUrl)).toBeInTheDocument();
      expect(document.querySelector('a')).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Actions'}));

      expect(
        screen.queryByRole('menuitemradio', {name: 'Open external link'})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Open link'})
      ).not.toBeInTheDocument();
    }
  );

  it.each([
    ['span.name', 6],
    ['span.description', 5],
  ])(
    'renders %s as a direct external link without menu actions',
    async (field, columnIndex) => {
      const fullUrl = 'https://example.com/v1/api/auth/register';
      render(
        <Wrapper>
          <FieldRenderer
            column={eventView.getColumns()[columnIndex]}
            data={{...mockedEventData, [field]: fullUrl}}
            meta={{}}
          />
        </Wrapper>,
        {organization}
      );

      expect(screen.getByRole('link', {name: fullUrl})).toHaveAttribute('href', fullUrl);

      await userEvent.click(screen.getByRole('button', {name: 'Actions'}));

      expect(
        screen.queryByRole('menuitemradio', {name: 'Open external link'})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Open link'})
      ).not.toBeInTheDocument();
    }
  );
});
