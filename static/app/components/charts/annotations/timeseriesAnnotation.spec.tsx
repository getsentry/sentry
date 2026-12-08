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
    annotationType: 'inbound_filter_change',
    scope: 'global',
    severity: 'low',
    pinned: false,
    title: 'localhost updated',
    description: "Built-in filter 'localhost' for errors updated",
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
        title: 'localhost updated',
        description: "Built-in filter 'localhost' for errors updated",
      })
    );
  });

  it('uses the description as the title of an annotation without one', () => {
    const item = timeseriesAnnotationToItem(annotation({title: ''}));

    expect(item.title).toBe("Built-in filter 'localhost' for errors updated");
    expect(item.description).toBeUndefined();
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
