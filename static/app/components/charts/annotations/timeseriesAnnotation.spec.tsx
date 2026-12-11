import {
  timeseriesAnnotationToItem,
  type TimeseriesAnnotation,
} from './timeseriesAnnotation';

function annotation(overrides: Partial<TimeseriesAnnotation>): TimeseriesAnnotation {
  return {
    id: '1',
    organizationId: '1',
    projectId: null,
    environmentId: null,
    startTimestamp: '2026-11-03T13:00:00Z',
    endTimestamp: null,
    intervalType: 'point',
    annotationType: 'custom',
    scope: 'global',
    severity: 'low',
    pinned: false,
    title: 'Load test',
    description: 'Synthetic traffic against checkout',
    tags: null,
    createdBy: null,
    createdByLabel: null,
    dateAdded: '2026-11-03T13:00:00Z',
    dateUpdated: '2026-11-03T13:00:00Z',
    ...overrides,
  };
}

describe('timeseriesAnnotationToItem', () => {
  it('takes the title and description from the annotation', () => {
    expect(timeseriesAnnotationToItem(annotation({}))).toEqual(
      expect.objectContaining({
        kind: 'timeseriesAnnotation',
        title: 'Load test',
        description: 'Synthetic traffic against checkout',
      })
    );
  });

  it('uses the description as the title of an annotation without one', () => {
    const item = timeseriesAnnotationToItem(annotation({title: ''}));

    expect(item.title).toBe('Synthetic traffic against checkout');
    expect(item.description).toBeUndefined();
  });

  it('names a built-in filter and drops the key from its description', () => {
    const item = timeseriesAnnotationToItem(
      annotation({
        annotationType: 'inbound_filter_change',
        title: 'web-crawlers updated',
        description: "Built-in filter 'web-crawlers' for errors updated",
        tags: {filter: 'web-crawlers'},
      })
    );

    expect(item.title).toBe('Web crawler filter updated');
    expect(item.description).toBe('Built-in filter for errors updated');
  });

  it('calls the filtered-transaction filter the health check filter', () => {
    const item = timeseriesAnnotationToItem(
      annotation({
        annotationType: 'inbound_filter_change',
        title: 'filtered-transaction updated',
        description: "Built-in filter 'filtered-transaction' for spans updated",
        tags: {filter: 'filtered-transaction'},
      })
    );

    expect(item.title).toBe('Health check filter updated');
  });

  it('keeps the title of a custom filter and drops its name from the description', () => {
    const item = timeseriesAnnotationToItem(
      annotation({
        annotationType: 'inbound_filter_change',
        title: 'block-bots_v2 deleted',
        description: "Custom filter 'block-bots_v2' for spans with 2 conditions deleted",
        tags: {filter_id: '7', data_type: 'span'},
      })
    );

    expect(item.title).toBe('block-bots_v2 deleted');
    expect(item.description).toBe('Custom filter for spans with 2 conditions deleted');
  });

  it('maps releases from the list', () => {
    expect(
      timeseriesAnnotationToItem({
        id: '900',
        organizationId: '1',
        annotationType: 'releases',
        startTimestamp: '2026-11-03T13:00:00Z',
        endTimestamp: null,
        intervalType: 'point',
        pinned: false,
        title: 'frontend@8dbd0523db76',
        description:
          "Release '8dbd0523db76' deployed to production: 4 commits by 1 author",
        dateAdded: '2026-11-03T13:00:00Z',
      })
    ).toEqual({
      id: 'release:900',
      kind: 'release',
      category: 'release',
      start: new Date('2026-11-03T13:00:00Z').getTime(),
      title: 'frontend@8dbd0523db76',
      description: "Release '8dbd0523db76' deployed to production: 4 commits by 1 author",
    });
  });
});
