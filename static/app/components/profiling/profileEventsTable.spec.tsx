import {ProjectFixture} from 'sentry-fixture/project';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import {FieldValueType} from 'sentry/utils/fields/types';
import type {EventsResults} from 'sentry/utils/profiling/hooks/types';

import {ProfileEventsTable} from './profileEventsTable';

function customEncodeURIComponent(str: string) {
  return encodeURIComponent(str).replace(/[!'()*]/g, c => {
    return '%' + c.charCodeAt(0).toString(16);
  });
}

const project = ProjectFixture({id: '1', slug: 'foo'});

describe('ProfileEventsTable', () => {
  beforeEach(() => {
    ProjectsStore.loadInitialData([project]);
  });

  it('renders loading', () => {
    const {organization} = initializeOrg();

    const columns = ['count()' as const];
    const sort = {key: 'count()' as const, order: 'desc' as const};

    render(
      <ProfileEventsTable
        columns={columns}
        data={null}
        error={null}
        isLoading
        sort={sort}
      />,
      {organization}
    );

    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
  });

  it('renders error', () => {
    const {organization} = initializeOrg();

    const columns = ['count()' as const];
    const sort = {key: 'count()' as const, order: 'desc' as const};

    render(
      <ProfileEventsTable
        columns={columns}
        data={null}
        error="error"
        isLoading={false}
        sort={sort}
      />,
      {organization}
    );

    expect(screen.getByTestId('loading-error')).toBeInTheDocument();
  });

  it('renders asc sort links on the header', () => {
    const {organization} = initializeOrg();

    const columns = ['count()' as const];
    const sort = {key: 'count()' as const, order: 'desc' as const};

    render(
      <ProfileEventsTable
        columns={columns}
        data={null}
        error={null}
        isLoading
        sort={sort}
        sortableColumns={new Set(columns)}
      />,
      {organization}
    );

    const link = screen.getByRole('link', {name: 'Count()'});
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute(
      'href',
      `/mock-pathname/?sort=${customEncodeURIComponent('count()')}`
    );
  });

  it('renders desc sort links on the header', () => {
    const {organization} = initializeOrg();

    const columns = ['count()' as const];
    const sort = {key: 'count()' as const, order: 'asc' as const};

    render(
      <ProfileEventsTable
        columns={columns}
        data={null}
        error={null}
        isLoading
        sort={sort}
        sortableColumns={new Set(columns)}
      />,
      {organization}
    );

    const link = screen.getByRole('link', {name: 'Count()'});
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute(
      'href',
      `/mock-pathname/?sort=${customEncodeURIComponent('-count()')}`
    );
  });

  it('renders formatted values', () => {
    const {organization} = initializeOrg();

    const columns = ['transaction', 'project.id', 'p50()', 'count()'] as const;

    const data: EventsResults<(typeof columns)[number]> = {
      data: [{transaction: 'bar', 'project.id': 1, 'p50()': 100, 'count()': 123}],
      meta: {
        fields: {
          transaction: FieldValueType.STRING,
          'project.id': FieldValueType.INTEGER,
          'p50()': FieldValueType.DURATION,
          'count()': FieldValueType.INTEGER,
        },
        units: {
          transaction: null,
          'project.id': null,
          'p50()': 'millisecond',
          'count()': null,
        },
      },
    };

    const sort = {key: 'transaction' as const, order: 'asc' as const};

    render(
      <ProfileEventsTable
        columns={columns.slice()}
        data={data}
        error={null}
        isLoading={false}
        sort={sort}
        sortableColumns={new Set(columns)}
      />,
      {organization}
    );

    // project
    expect(screen.getByRole('cell', {name: 'View Project Details'})).toBeInTheDocument();

    // the transaction is both a cell and a link
    expect(screen.getByRole('link', {name: 'bar'})).toBeInTheDocument();
    expect(screen.getByRole('cell', {name: 'bar'})).toBeInTheDocument();

    expect(screen.getByRole('cell', {name: '100.00ms'})).toBeInTheDocument();

    // count()
    expect(screen.getByRole('cell', {name: '123'})).toBeInTheDocument();
  });
});
