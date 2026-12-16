import type {CustomInboundFilter} from './customFilterModal';
import {getNextCustomFilterSort, sortCustomFilters} from './customFilters';

function makeFilter(
  overrides: Partial<CustomInboundFilter> & {id: string}
): CustomInboundFilter {
  return {
    active: true,
    conditions: [],
    dateCreated: '2026-01-01T00:00:00Z',
    dateUpdated: '2026-01-01T00:00:00Z',
    name: overrides.id,
    updatedBy: null,
    ...overrides,
  };
}

describe('sortCustomFilters', () => {
  const filters = [
    makeFilter({id: '1', name: 'beta', dateCreated: '2026-01-02T00:00:00Z'}),
    makeFilter({
      id: '2',
      name: 'alpha',
      active: false,
      dateCreated: '2026-01-03T00:00:00Z',
    }),
    makeFilter({id: '3', name: null, dateCreated: '2026-01-01T00:00:00Z'}),
  ];
  const totals = new Map([
    ['1', 10],
    ['2', 100],
    ['3', 1],
  ]);
  const filteredTotal = (filter: CustomInboundFilter) => totals.get(filter.id) ?? 0;
  const ids = (sorted: CustomInboundFilter[]) => sorted.map(filter => filter.id);

  it('keeps creation order without a sort', () => {
    expect(ids(sortCustomFilters(filters, null, filteredTotal))).toEqual([
      '1',
      '2',
      '3',
    ]);
  });

  it('sorts by name, with unnamed filters first ascending', () => {
    expect(
      ids(sortCustomFilters(filters, {field: 'name', direction: 'asc'}, filteredTotal))
    ).toEqual(['3', '2', '1']);
    expect(
      ids(sortCustomFilters(filters, {field: 'name', direction: 'desc'}, filteredTotal))
    ).toEqual(['1', '2', '3']);
  });

  it('sorts by filtered total and creation date', () => {
    expect(
      ids(
        sortCustomFilters(filters, {field: 'filtered', direction: 'desc'}, filteredTotal)
      )
    ).toEqual(['2', '1', '3']);
    expect(
      ids(
        sortCustomFilters(filters, {field: 'created', direction: 'desc'}, filteredTotal)
      )
    ).toEqual(['2', '1', '3']);
  });

  it('sorts active filters first descending and does not mutate the input', () => {
    const sorted = sortCustomFilters(
      filters,
      {field: 'active', direction: 'desc'},
      filteredTotal
    );
    expect(ids(sorted)).toEqual(['1', '3', '2']);
    expect(ids(filters)).toEqual(['1', '2', '3']);
  });
});

describe('getNextCustomFilterSort', () => {
  it('starts names ascending and totals descending, then toggles', () => {
    expect(getNextCustomFilterSort('name', null)).toEqual({
      field: 'name',
      direction: 'asc',
    });
    expect(getNextCustomFilterSort('filtered', null)).toEqual({
      field: 'filtered',
      direction: 'desc',
    });
    expect(
      getNextCustomFilterSort('filtered', {field: 'filtered', direction: 'desc'})
    ).toEqual({field: 'filtered', direction: 'asc'});
    expect(
      getNextCustomFilterSort('name', {field: 'filtered', direction: 'asc'})
    ).toEqual({field: 'name', direction: 'asc'});
  });
});
