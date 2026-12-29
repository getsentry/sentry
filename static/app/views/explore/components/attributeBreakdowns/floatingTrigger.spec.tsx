import {parseAsString, useQueryStates} from 'nuqs';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {FloatingTrigger} from './floatingTrigger';

function ComparisonWithPendingEdit() {
  const [, setParams] = useQueryStates({query: parseAsString, table: parseAsString});
  return (
    <div onClickCapture={() => setParams({query: 'span.op:http', table: 'trace'})}>
      <FloatingTrigger
        chartIndex={1}
        params={{
          selectionState: {
            actionMenuPosition: null,
            isActionMenuVisible: true,
            selection: {panelId: 'panel', range: [1000, 2000]},
          },
          setSelectionState: jest.fn(),
          clearSelection: jest.fn(),
        }}
      />
    </div>
  );
}

describe('FloatingTrigger', () => {
  it('opens the selection and keeps the pending query in one history entry', async () => {
    const {router} = render(<ComparisonWithPendingEdit />, {
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/explore/traces/',
          query: {mode: 'aggregate', query: 'span.op:db'},
        },
      },
    });

    await userEvent.click(screen.getByText('Compare Attribute Breakdowns'));

    await waitFor(() =>
      expect(router.location.query).toEqual({
        mode: 'samples',
        query: 'span.op:http',
        table: 'attribute_breakdowns',
        chartSelection: JSON.stringify({
          chartIndex: 1,
          range: [1000, 2000],
          panelId: 'panel',
        }),
      })
    );
    router.navigate(-1);
    expect(router.location.query).toEqual({mode: 'aggregate', query: 'span.op:db'});
  });
});
