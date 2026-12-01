import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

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
});
