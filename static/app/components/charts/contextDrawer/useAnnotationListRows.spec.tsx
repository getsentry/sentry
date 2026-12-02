import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import type {AnnotationItem} from 'sentry/components/charts/annotations/types';

import {useAnnotationListRows} from './useAnnotationListRows';

function annotation(id: string, start: number, pinned = false): AnnotationItem {
  return {id, kind: 'timeseriesAnnotation', category: 'custom', start, title: id, pinned};
}

describe('useAnnotationListRows', () => {
  it('merges every kind into one list, newest first', () => {
    const items: AnnotationItem[] = [
      {
        id: 'release:1.0.0',
        kind: 'release',
        category: 'release',
        start: 1,
        title: '1.0.0',
      },
      {
        id: 'flag:1',
        kind: 'flag',
        category: 'feature_flag_change',
        start: 3,
        title: 'new-checkout',
      },
      annotation('outage', 2),
    ];

    const {result} = renderHookWithProviders(() => useAnnotationListRows(items));

    expect(result.current.rows.map(({id}) => id)).toEqual([
      'flag:1',
      'outage',
      'release:1.0.0',
    ]);
  });

  it('puts pinned annotations first', () => {
    const items = [annotation('newest', 3), annotation('pinned', 1, true)];

    const {result} = renderHookWithProviders(() => useAnnotationListRows(items));

    expect(result.current.rows.map(({id}) => id)).toEqual(['pinned', 'newest']);
  });

  it('groups by kind in reverse when ascending, keeping pinned annotations first', () => {
    const items: AnnotationItem[] = [
      annotation('custom-2', 2),
      {...annotation('outage', 5), category: 'sentry_outage'},
      {id: 'release', kind: 'release', category: 'release', start: 1, title: 'release'},
      annotation('custom-3', 3),
      annotation('pinned', 0, true),
    ];

    const {result} = renderHookWithProviders(() => useAnnotationListRows(items), {
      initialRouterConfig: {
        location: {pathname: '/', query: {contextSort: 'kind', contextSortDir: 'asc'}},
      },
    });

    expect(result.current.rows.map(({id}) => id)).toEqual([
      'pinned',
      'custom-2',
      'custom-3',
      'outage',
      'release',
    ]);
  });

  it('filters to the selected types and counts every type', () => {
    const items: AnnotationItem[] = [
      {...annotation('outage', 2), category: 'sentry_outage'},
      annotation('deploy', 1),
      annotation('rollback', 3),
    ];

    const {result} = renderHookWithProviders(() => useAnnotationListRows(items), {
      initialRouterConfig: {location: {pathname: '/', query: {contextTypes: 'custom'}}},
    });

    expect(result.current.rows.map(({id}) => id)).toEqual(['rollback', 'deploy']);
    expect(result.current.total).toBe(2);
    expect(result.current.categoryCounts).toEqual([
      {category: 'sentry_outage', count: 1},
      {category: 'custom', count: 2},
    ]);
  });

  it('goes back to the first page when the types change', async () => {
    const items = Array.from({length: 20}, (_, index) =>
      annotation(`annotation-${index}`, index)
    );

    const {result, router} = renderHookWithProviders(() => useAnnotationListRows(items), {
      initialRouterConfig: {location: {pathname: '/', query: {contextPage: '1'}}},
    });

    act(() => result.current.setTypes(['custom']));

    await waitFor(() => expect(router.location.query.contextTypes).toBe('custom'));
    expect(router.location.query.contextPage).toBeUndefined();
  });

  it('clamps the page to the last one', () => {
    const items = Array.from({length: 20}, (_, index) =>
      annotation(`annotation-${index}`, index)
    );

    const {result} = renderHookWithProviders(() => useAnnotationListRows(items), {
      initialRouterConfig: {location: {pathname: '/', query: {contextPage: '5'}}},
    });

    expect(result.current.page).toBe(1);
    expect(result.current.pageCount).toBe(2);
    expect(result.current.rows.map(({id}) => id)).toEqual([
      'annotation-4',
      'annotation-3',
      'annotation-2',
      'annotation-1',
      'annotation-0',
    ]);
  });

  it('starts on the page with the first selected annotation until a page is picked', () => {
    const items = Array.from({length: 20}, (_, index) =>
      annotation(`annotation-${index}`, index)
    );
    const isSelected = (item: AnnotationItem) => item.start <= 2;

    const {result} = renderHookWithProviders(() =>
      useAnnotationListRows(items, isSelected)
    );
    expect(result.current.page).toBe(1);

    const {result: pickedResult} = renderHookWithProviders(
      () => useAnnotationListRows(items, isSelected),
      {initialRouterConfig: {location: {pathname: '/', query: {contextPage: '0'}}}}
    );
    expect(pickedResult.current.page).toBe(0);
  });
});
