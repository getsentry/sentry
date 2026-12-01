import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import type {AnnotationItem} from 'sentry/components/charts/annotations/types';

import {AnnotationsPanel} from './annotationsPanel';

function change(id: string, start = 0, pinned = false): AnnotationItem {
  return {id, kind: 'timeseriesAnnotation', category: 'custom', start, title: id, pinned};
}

describe('AnnotationsPanel', () => {
  it('lists every annotation under a count', () => {
    render(
      <AnnotationsPanel
        items={[
          {
            id: 'release:frontend@1.2.0',
            kind: 'release',
            category: 'release',
            start: 0,
            title: 'frontend@1.2.0',
          },
          {
            id: 'flag:1',
            kind: 'flag',
            category: 'feature_flag_change',
            start: 0,
            title: 'new-checkout',
            action: 'updated',
          },
          {...change('Delayed ingestion'), category: 'sentry_outage'},
        ]}
      />
    );

    expect(screen.getByRole('heading', {name: '3 annotations'})).toBeInTheDocument();
    expect(screen.getByText("Release '1.2.0'")).toBeInTheDocument();
    expect(screen.getByText('new-checkout')).toBeInTheDocument();
    expect(screen.getByText('Updated')).toBeInTheDocument();
    expect(screen.getByRole('img', {name: 'Sentry outage'})).toBeInTheDocument();
  });

  it('marks pinned annotations with a pin', () => {
    render(<AnnotationsPanel items={[change('pinned', 0, true), change('unpinned')]} />);

    const [pinnedRow, unpinnedRow] = within(
      screen.getByRole('table', {name: 'Annotations'})
    ).getAllByRole('row');
    expect(within(pinnedRow!).getByRole('img', {name: 'Pinned'})).toBeInTheDocument();
    expect(
      within(unpinnedRow!).queryByRole('img', {name: 'Pinned'})
    ).not.toBeInTheDocument();
  });

  it('pages through annotations 15 at a time', async () => {
    const items = Array.from({length: 16}, (_, index) =>
      change(`annotation-${index}`, index)
    );

    const {router} = render(<AnnotationsPanel items={items} />);

    expect(screen.queryByText('annotation-0')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Next'}));

    expect(router.location.query.contextPage).toBe('1');
    expect(await screen.findByText('annotation-0')).toBeInTheDocument();
  });

  it('says when there are no annotations', () => {
    render(<AnnotationsPanel items={[]} />);

    expect(screen.getByText('No annotations')).toBeInTheDocument();
  });
});
