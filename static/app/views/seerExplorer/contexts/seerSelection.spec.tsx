import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {SeerSelectionToggle} from 'sentry/views/seerExplorer/components/seerSelectionToggle';
import * as seerExplorerUtils from 'sentry/views/seerExplorer/utils';

import {useLLMContext} from './llmContext';
import type {LLMContextSnapshot} from './llmContextTypes';
import {registerLLMContext} from './registerLLMContext';
import {useSeerSelectionContext} from './seerSelection';

type Row = {id: string};
const toSummary = (row: Row) => ({id: row.id});

function Table({
  rows,
  selectedIds,
  allSelected,
  total,
}: {
  rows: Row[];
  selectedIds: 'all' | string[];
  allSelected?: boolean;
  total?: number;
}) {
  useSeerSelectionContext({
    itemType: 'alert',
    rows,
    selectedIds,
    allSelected,
    toSummary,
    total,
  });
  return null;
}

const AlertList = registerLLMContext(
  'alert-list',
  function AlertList(props: {
    rows: Row[];
    selectedIds: 'all' | string[];
    allSelected?: boolean;
    total?: number;
  }) {
    useLLMContext({title: 'Alerts'});
    return <Table {...props} />;
  }
);

function makeCapture() {
  const ref: {current: (() => LLMContextSnapshot) | null} = {current: null};
  function Capture() {
    const {getLLMContext} = useLLMContext();
    // oxlint-disable-next-line react/immutability
    ref.current = getLLMContext;
    return null;
  }
  return {Capture, snapshot: () => ref.current!()};
}

const rows = [{id: '1'}, {id: '2'}, {id: '3'}];

describe('useSeerSelectionContext', () => {
  beforeEach(() => {
    jest
      .spyOn(seerExplorerUtils, 'usePageRouteString')
      .mockReturnValue('/monitors/alerts/');
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('registers a selection node under the page node only while rows are selected', async () => {
    const {Capture, snapshot} = makeCapture();
    const {rerender} = render(
      <div>
        <AlertList rows={rows} selectedIds={[]} />
        <Capture />
      </div>
    );
    expect(snapshot().nodes[0]?.children).toEqual([]);

    rerender(
      <div>
        <AlertList rows={rows} selectedIds={['2']} />
        <Capture />
      </div>
    );
    await waitFor(() =>
      expect(snapshot().nodes[0]?.children).toEqual([
        expect.objectContaining({
          nodeType: 'selection',
          data: expect.objectContaining({
            itemType: 'alert',
            selectedCount: 1,
            allSelected: false,
            selectedItems: [{id: '2'}],
          }),
        }),
      ])
    );

    rerender(
      <div>
        <AlertList rows={rows} selectedIds={[]} />
        <Capture />
      </div>
    );
    await waitFor(() => expect(snapshot().nodes[0]?.children).toEqual([]));
  });

  it('sends at most 15 row summaries with the selected count', async () => {
    const manyRows = Array.from({length: 20}, (_, i) => ({id: String(i)}));
    const {Capture, snapshot} = makeCapture();
    render(
      <div>
        <Table rows={manyRows} selectedIds="all" />
        <Capture />
      </div>
    );

    await waitFor(() =>
      expect(snapshot().nodes).toEqual([
        expect.objectContaining({
          nodeType: 'selection',
          data: expect.objectContaining({
            selectedCount: 20,
            allSelected: true,
            selectedItems: manyRows.slice(0, 15),
          }),
        }),
      ])
    );
  });

  it('keeps counting selected rows the page no longer shows, and every match once all are selected', async () => {
    const {Capture, snapshot} = makeCapture();
    const secondPage = [{id: '3'}, {id: '4'}];
    const {rerender} = render(
      <div>
        <Table rows={secondPage} selectedIds={['1', '2']} total={40} />
        <Capture />
        <SeerSelectionToggle />
      </div>
    );

    expect(
      await screen.findByRole('button', {name: 'Include 2 alerts in context'})
    ).toBeInTheDocument();
    expect(snapshot().nodes[0]?.data).toEqual(
      expect.objectContaining({selectedCount: 2, selectedItems: []})
    );

    rerender(
      <div>
        <Table rows={secondPage} selectedIds={['1', '2']} allSelected total={40} />
        <Capture />
        <SeerSelectionToggle />
      </div>
    );

    expect(
      await screen.findByRole('button', {
        name: 'Include all 40 matching alerts in context',
      })
    ).toHaveTextContent('All alerts');
    expect(snapshot().nodes[0]?.data).toEqual(
      expect.objectContaining({selectedCount: 40, selectedItems: secondPage})
    );
  });

  it('leaves a selection turned off out of the page context until a new selection starts', async () => {
    const {Capture, snapshot} = makeCapture();
    const {rerender} = render(
      <div>
        <AlertList rows={rows} selectedIds={['1']} />
        <Capture />
        <SeerSelectionToggle />
      </div>
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Include 1 alert in context'})
    );
    expect(
      screen.getByRole('button', {name: 'Include 1 alert in context'})
    ).toHaveAttribute('aria-pressed', 'false');
    expect(snapshot().nodes[0]?.children).toEqual([]);

    rerender(
      <div>
        <AlertList rows={rows} selectedIds={['1', '2']} />
        <Capture />
        <SeerSelectionToggle />
      </div>
    );
    expect(
      await screen.findByRole('button', {name: 'Include 2 alerts in context'})
    ).toHaveAttribute('aria-pressed', 'false');
    expect(snapshot().nodes[0]?.children).toEqual([]);

    rerender(
      <div>
        <AlertList rows={rows} selectedIds={[]} />
        <Capture />
        <SeerSelectionToggle />
      </div>
    );
    await waitFor(() => expect(screen.queryByRole('button')).not.toBeInTheDocument());

    rerender(
      <div>
        <AlertList rows={rows} selectedIds={['3']} />
        <Capture />
        <SeerSelectionToggle />
      </div>
    );
    expect(
      await screen.findByRole('button', {name: 'Include 1 alert in context'})
    ).toHaveAttribute('aria-pressed', 'true');
    expect(snapshot().nodes[0]?.children).toEqual([
      expect.objectContaining({nodeType: 'selection'}),
    ]);
  });
});
