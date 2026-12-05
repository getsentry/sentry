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

const flagChange = {
  annotationType: 'feature_flag_change',
  title: 'new-checkout updated',
  description: "Feature flag 'new-checkout' updated via LaunchDarkly",
} as const;

describe('timeseriesAnnotationToItem', () => {
  it('takes the title and description from the annotation', () => {
    expect(timeseriesAnnotationToItem(annotation({}))).toEqual(
      expect.objectContaining({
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

  it('describes a flag change with its change description, then its flag description', () => {
    expect(
      timeseriesAnnotationToItem(
        annotation({
          ...flagChange,
          tags: {change_description: 'Roll out to 10%', flag_description: 'New checkout'},
        })
      )
    ).toEqual(
      expect.objectContaining({
        title: 'new-checkout updated',
        description: 'Roll out to 10%',
      })
    );
    expect(
      timeseriesAnnotationToItem(
        annotation({...flagChange, tags: {flag_description: 'New checkout'}})
      ).description
    ).toBe('New checkout');
  });

  it('leaves out the built sentence of a flag change without its own description', () => {
    const item = timeseriesAnnotationToItem(
      annotation({...flagChange, tags: {flag: 'new-checkout', action: 'updated'}})
    );

    expect(item.title).toBe('new-checkout updated');
    expect(item.description).toBeUndefined();
  });

  it('builds the title of a flag change without one from its tags', () => {
    const item = timeseriesAnnotationToItem(
      annotation({
        ...flagChange,
        title: '',
        tags: {flag: 'new-checkout', action: 'updated'},
      })
    );

    expect(item.title).toBe('new-checkout updated');
  });
});
