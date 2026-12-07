import type * as React from 'react';
import {ThemeProvider} from '@emotion/react';
import {render, screen, waitFor, within} from '@testing-library/react';
import userEvent, {PointerEventsCheckLevel} from '@testing-library/user-event';
import {expectTypeOf} from 'expect-type';

import {Container} from '@sentry/scraps/layout';
import {
  COL_WIDTH_UNDEFINED,
  TableCore,
  type TableColumnConfig,
} from '@sentry/scraps/table';
import {lightTheme} from '@sentry/scraps/theme';

import {dragHandle, dragMove} from '../../test/dragMove';

const COLUMNS: TableColumnConfig[] = [
  {key: 'name', width: 200},
  {key: 'count', width: 150},
  {key: 'age'},
];

function TestTable({
  columns = COLUMNS,
  ...props
}: Partial<React.ComponentProps<typeof TableCore>>) {
  return (
    <TableCore columns={columns} {...props}>
      <TableCore.Head>
        <TableCore.Row>
          {columns.map((column, index) => (
            <TableCore.HeadCell columnIndex={index} key={column.key}>
              {column.key}
            </TableCore.HeadCell>
          ))}
        </TableCore.Row>
      </TableCore.Head>
      <TableCore.Body>
        <TableCore.Row>
          {columns.map(column => (
            <TableCore.Cell key={column.key}>{`${column.key}-value`}</TableCore.Cell>
          ))}
        </TableCore.Row>
      </TableCore.Body>
    </TableCore>
  );
}

const gridTemplate = () => screen.getByRole('table').style.gridTemplateColumns;
// Resize handles receive pointer events through their ::before hit area.
const resizers = () => screen.getAllByRole('separator');

describe('TableCore', () => {
  it('requires columns', () => {
    expectTypeOf<React.ComponentProps<typeof TableCore>>()
      .toHaveProperty('columns')
      .toEqualTypeOf<TableColumnConfig[]>();
  });

  it('sorts from an accessible header button', async () => {
    const onSort = jest.fn();
    renderWithTheme(
      <TableCore columns={[{key: 'duration'}]}>
        <TableCore.Head>
          <TableCore.Row>
            <TableCore.HeadCell sort="desc" onSort={onSort}>
              Duration
            </TableCore.HeadCell>
          </TableCore.Row>
        </TableCore.Head>
      </TableCore>
    );
    expect(screen.getByRole('columnheader')).toHaveAttribute('aria-sort', 'descending');
    await userEvent.click(screen.getByRole('button', {name: 'Duration'}));
    expect(onSort).toHaveBeenCalledTimes(1);
  });

  it('links to the sort destination outside the app router', () => {
    renderWithTheme(
      <TableCore columns={[{key: 'duration'}]}>
        <TableCore.Head>
          <TableCore.Row>
            <TableCore.HeadCell to="/sorted/">Duration</TableCore.HeadCell>
          </TableCore.Row>
        </TableCore.Head>
      </TableCore>
    );
    expect(screen.getByRole('link', {name: 'Duration'})).toHaveAttribute(
      'href',
      '/sorted/'
    );
  });

  it('exposes table semantics when rendered', () => {
    renderWithTheme(<TestTable />);

    const table = screen.getByRole('table');
    expect(within(table).getAllByRole('columnheader')).toHaveLength(3);
    expect(within(table).getAllByRole('row')).toHaveLength(2);
    expect(within(table).getAllByRole('cell')).toHaveLength(3);
  });

  it('takes a more specific role when given one', () => {
    renderWithTheme(<TestTable aria-label="Tree" role="treegrid" />);

    expect(screen.getByRole('treegrid', {name: 'Tree'})).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });

  it.each([
    {
      name: 'sizes declared widths and lets the last column absorb slack',
      columns: COLUMNS,
      expected: '200px 150px minmax(90px, auto)',
    },
    {
      name: 'raises widths below the minimum up to the minimum',
      columns: [{key: 'a', width: 10}, {key: 'b'}],
      expected: '90px minmax(90px, auto)',
    },
    {
      name: 'uses string widths verbatim',
      columns: [{key: 'a', width: 'min-content'}, {key: 'b'}],
      expected: 'min-content minmax(90px, auto)',
    },
  ])('$name', ({columns, expected}) => {
    renderWithTheme(<TestTable columns={columns} />);

    expect(gridTemplate()).toBe(expected);
  });

  it('pins the last column to its declared width when the last column is not flexible', () => {
    renderWithTheme(
      <TestTable
        columns={[
          {key: 'name', width: 200},
          {key: 'count', width: 150},
        ]}
        flexibleLastColumn={false}
      />
    );

    expect(gridTemplate()).toBe('200px 150px');
  });

  it('restores the auto width of a non-flexible column when its handle is double-clicked', async () => {
    renderWithTheme(
      <TestTable
        columns={[{key: 'a', width: 200}, {key: 'b'}]}
        flexibleLastColumn={false}
      />
    );

    await userEvent.dblClick(resizers()[0]!, {
      pointerEventsCheck: PointerEventsCheckLevel.Never,
    });

    await waitFor(() =>
      expect(gridTemplate()).toBe('minmax(90px, auto) minmax(90px, auto)')
    );
  });

  it('prepends fixed tracks when given prependColumnWidths', () => {
    renderWithTheme(<TestTable prependColumnWidths={['40px', 'min-content']} />);

    expect(gridTemplate()).toBe('40px min-content 200px 150px minmax(90px, auto)');
  });

  it('renders a resize handle for every resizable column except the last', () => {
    renderWithTheme(
      <TestTable columns={[{key: 'a'}, {key: 'b', resizable: false}, {key: 'c'}]} />
    );

    expect(resizers()).toHaveLength(1);
  });

  it('writes the dragged width into the grid template while resizing', async () => {
    renderWithTheme(<TestTable />);

    dragHandle(resizers()[0]!, {from: 100, to: 400});

    await waitFor(() => expect(gridTemplate()).toBe('300px 150px minmax(90px, auto)'));
  });

  it('clamps a drag below the minimum width up to the minimum', async () => {
    renderWithTheme(<TestTable />);

    dragHandle(resizers()[0]!, {from: 100, to: 110});

    await waitFor(() => expect(gridTemplate()).toBe('90px 150px minmax(90px, auto)'));
  });

  it('reports the final width to onColumnResize when a drag ends', () => {
    const onColumnResize = jest.fn();
    renderWithTheme(<TestTable onColumnResize={onColumnResize} />);

    dragHandle(resizers()[1]!, {from: 100, to: 350});

    expect(onColumnResize).toHaveBeenCalledWith(1, 250);
  });

  describe('with a flexible column before the dragged one', () => {
    const flexibleFirstColumns: TableColumnConfig[] = [
      {key: 'name'},
      {key: 'count', width: 150},
      {key: 'age'},
    ];

    beforeEach(() => {
      const getComputedStyle = window.getComputedStyle;

      jest.spyOn(window, 'getComputedStyle').mockImplementation(element => {
        if (element.getAttribute('role') !== 'table') {
          return getComputedStyle(element);
        }

        const style = document.createElement('div').style;
        style.gridTemplateColumns = '500px 150px 300px';
        return style;
      });
    });

    afterEach(() => {
      jest.restoreAllMocks();
    });

    it('keeps the flexible column at its rendered width when a later column is resized', async () => {
      renderWithTheme(<TestTable columns={flexibleFirstColumns} />);

      dragHandle(resizers()[1]!, {from: 100, to: 350});

      await waitFor(() => expect(gridTemplate()).toBe('500px 250px minmax(90px, auto)'));
    });

    it('reports the pinned width before the dragged width when the drag ends', () => {
      const onColumnResize = jest.fn();
      renderWithTheme(
        <TestTable columns={flexibleFirstColumns} onColumnResize={onColumnResize} />
      );

      dragHandle(resizers()[1]!, {from: 100, to: 350});

      expect(onColumnResize.mock.calls).toEqual([
        [0, 500],
        [1, 250],
      ]);
    });

    it('keeps the flexible column flexible when the last column is not flexible', () => {
      const onColumnResize = jest.fn();
      renderWithTheme(
        <TestTable
          columns={flexibleFirstColumns}
          flexibleLastColumn={false}
          onColumnResize={onColumnResize}
        />
      );

      dragHandle(resizers()[1]!, {from: 100, to: 350});

      expect(onColumnResize.mock.calls).toEqual([[1, 250]]);
    });

    it('pins the flexible column when a later handle is arrowed', async () => {
      const onColumnResize = jest.fn();
      renderWithTheme(
        <TestTable columns={flexibleFirstColumns} onColumnResize={onColumnResize} />
      );

      await userEvent.tab();
      await userEvent.tab();
      await userEvent.keyboard('{ArrowRight}');

      expect(onColumnResize.mock.calls).toEqual([
        [0, 500],
        [1, 90],
      ]);
    });

    it.each(['max-content', 'minmax(max-content, auto)'])(
      'does not pin a %s column when a later column is resized',
      width => {
        const onColumnResize = jest.fn();
        renderWithTheme(
          <TestTable
            columns={[{key: 'star', width}, ...flexibleFirstColumns.slice(1)]}
            onColumnResize={onColumnResize}
          />
        );

        dragHandle(resizers()[1]!, {from: 100, to: 350});

        expect(onColumnResize.mock.calls).toEqual([[1, 250]]);
      }
    );

    it('does not pin a flexible column narrower than the minimum width', () => {
      const onColumnResize = jest.fn();
      renderWithTheme(
        <TestTable
          columns={flexibleFirstColumns}
          minimumColumnWidth={600}
          onColumnResize={onColumnResize}
        />
      );

      dragHandle(resizers()[1]!, {from: 100, to: 350});

      expect(onColumnResize.mock.calls).toEqual([[1, 600]]);
    });

    it('does not pin a column that cannot be resized', () => {
      const onColumnResize = jest.fn();
      renderWithTheme(
        <TestTable
          columns={[{key: 'name', resizable: false}, ...flexibleFirstColumns.slice(1)]}
          onColumnResize={onColumnResize}
        />
      );

      dragHandle(resizers()[0]!, {from: 100, to: 350});

      expect(onColumnResize.mock.calls).toEqual([[1, 250]]);
    });

    it('does not pin anything when a handle is pressed without moving', () => {
      const onColumnResize = jest.fn();
      renderWithTheme(
        <TestTable columns={flexibleFirstColumns} onColumnResize={onColumnResize} />
      );

      dragHandle(resizers()[1]!, {from: 100, to: 100});

      expect(onColumnResize).not.toHaveBeenCalled();
    });

    it('maps pinned widths past prepended and hidden columns', () => {
      const onColumnResize = jest.fn();
      renderWithTheme(
        <TestTable
          columns={[
            {key: 'hidden', visible: false},
            {key: 'name'},
            {key: 'count', width: 150},
            {key: 'age'},
          ]}
          onColumnResize={onColumnResize}
          prependColumnWidths={['40px']}
        />
      );

      dragHandle(resizers()[1]!, {from: 100, to: 350});

      expect(onColumnResize.mock.calls).toEqual([
        [1, 150],
        [2, 250],
      ]);
    });
  });

  it('retains the resized width when no onColumnResize is provided', async () => {
    renderWithTheme(<TestTable />);

    dragHandle(resizers()[0]!, {from: 100, to: 400});
    await waitFor(() => expect(gridTemplate()).toBe('300px 150px minmax(90px, auto)'));
    await userEvent.click(screen.getByRole('table'));

    expect(gridTemplate()).toBe('300px 150px minmax(90px, auto)');
  });

  it('restores the auto width when a resize handle is double-clicked', async () => {
    renderWithTheme(<TestTable />);

    await userEvent.dblClick(resizers()[0]!, {
      pointerEventsCheck: PointerEventsCheckLevel.Never,
    });

    await waitFor(() =>
      expect(gridTemplate()).toBe('minmax(90px, auto) 150px minmax(90px, auto)')
    );
  });

  it('reports an undefined width to onColumnResize when a handle is double-clicked', async () => {
    const onColumnResize = jest.fn();
    renderWithTheme(<TestTable onColumnResize={onColumnResize} />);

    await userEvent.dblClick(resizers()[0]!, {
      pointerEventsCheck: PointerEventsCheckLevel.Never,
    });

    expect(onColumnResize).toHaveBeenCalledWith(0, COL_WIDTH_UNDEFINED);
  });

  it('places a resize handle in the tab order', async () => {
    renderWithTheme(<TestTable />);

    await userEvent.tab();

    expect(resizers()[0]).toHaveFocus();
  });

  it('exposes a resize handle as a vertical separator', () => {
    renderWithTheme(<TestTable />);

    expect(resizers()[0]).toHaveAttribute('aria-orientation', 'vertical');
  });

  it('names each resize handle after the column it resizes', () => {
    renderWithTheme(<TestTable />);

    expect(resizers()[0]).toHaveAccessibleName('name');
    expect(resizers()[1]).toHaveAccessibleName('count');
  });

  it('leaves each header cell named by its own content', () => {
    renderWithTheme(<TestTable />);

    expect(screen.getAllByRole('columnheader')[0]).toHaveAccessibleName('name');
  });

  it('commits a resize when a focused handle is arrowed', async () => {
    const onColumnResize = jest.fn();
    renderWithTheme(<TestTable onColumnResize={onColumnResize} />);

    await userEvent.tab();
    await userEvent.keyboard('{ArrowRight}');

    expect(onColumnResize).toHaveBeenCalledWith(0, 90);
  });

  it('does not commit a resize when a handle is right-clicked', () => {
    const onColumnResize = jest.fn();
    renderWithTheme(<TestTable onColumnResize={onColumnResize} />);

    dragHandle(resizers()[0]!, {button: 2, from: 100, to: 400});

    expect(onColumnResize).not.toHaveBeenCalled();
  });

  it('sizes the other columns from the latest widths when a re-render lands mid-drag', async () => {
    const {rerender} = renderWithTheme(<TestTable />);

    dragHandle(resizers()[0]!, {from: 100, to: 400, release: false});
    await waitFor(() => expect(gridTemplate()).toBe('300px 150px minmax(90px, auto)'));

    rerender(
      <TestTable
        columns={[{key: 'name', width: 200}, {key: 'count', width: 400}, {key: 'age'}]}
      />
    );
    dragMove({to: 450});

    await waitFor(() => expect(gridTemplate()).toBe('350px 400px minmax(90px, auto)'));
  });

  it('keeps the in-progress width when an unrelated re-render lands mid-drag', async () => {
    const {rerender} = renderWithTheme(<TestTable aria-label="before" />);

    dragHandle(resizers()[0]!, {from: 100, to: 400, release: false});
    await waitFor(() => expect(gridTemplate()).toBe('300px 150px minmax(90px, auto)'));

    rerender(<TestTable columns={[...COLUMNS]} aria-label="after" />);

    expect(screen.getByRole('table')).toHaveAttribute('aria-label', 'after');
    expect(gridTemplate()).toBe('300px 150px minmax(90px, auto)');
  });

  describe('responsive columns', () => {
    // `clientWidth` is an accessor on Element.prototype, not HTMLElement.
    const setClientWidth = (width: number) => {
      jest.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(width);
    };

    afterEach(() => {
      jest.restoreAllMocks();
    });

    const RESPONSIVE_COLUMNS: TableColumnConfig[] = [
      {key: 'name', width: {zero: 120, xl: 200}},
      {key: 'age', visible: {xl: true}, width: 150},
      {key: 'count'},
    ];

    it('sizes a column by the width its container width resolves to', () => {
      // Container scale: xl = 768px, 2xl = 896px -> 800px resolves to xl.
      setClientWidth(800);
      renderWithTheme(
        <Container containerType="inline-size">
          <TestTable columns={RESPONSIVE_COLUMNS} />
        </Container>
      );

      expect(gridTemplate()).toBe('200px 150px minmax(90px, auto)');
    });

    it('drops the track of a column hidden at the container width', () => {
      setClientWidth(400);
      renderWithTheme(
        <Container containerType="inline-size">
          <TestTable columns={RESPONSIVE_COLUMNS} />
        </Container>
      );

      expect(gridTemplate()).toBe('120px minmax(90px, auto)');
    });

    it('keeps a column visible at the base when its `visible` says so', () => {
      setClientWidth(400);
      renderWithTheme(
        <Container containerType="inline-size">
          <TestTable
            columns={[{key: 'name'}, {key: 'age', visible: {zero: true, xl: false}}]}
          />
        </Container>
      );

      expect(gridTemplate()).toBe('minmax(90px, auto) minmax(90px, auto)');
    });

    it('leaves the last visible column flexible when a later column is hidden', () => {
      setClientWidth(400);
      renderWithTheme(
        <Container containerType="inline-size">
          <TestTable
            columns={[
              {key: 'name', width: 120},
              {key: 'age', visible: {xl: true}, width: 150},
            ]}
          />
        </Container>
      );

      expect(gridTemplate()).toBe('minmax(120px, auto)');
    });

    it('omits the resize handle of a column hidden at the container width', () => {
      setClientWidth(400);
      renderWithTheme(
        <Container containerType="inline-size">
          <TestTable columns={RESPONSIVE_COLUMNS} />
        </Container>
      );

      expect(resizers()).toHaveLength(1);
      expect(resizers()[0]).toHaveAccessibleName('name');
    });

    it('reports the config index of a resized column to onColumnResize', () => {
      const onColumnResize = jest.fn();
      setClientWidth(400);
      renderWithTheme(
        <Container containerType="inline-size">
          <TestTable
            columns={[
              {key: 'name', visible: {xl: true}, width: 200},
              {key: 'age', width: 150},
              {key: 'count'},
            ]}
            onColumnResize={onColumnResize}
          />
        </Container>
      );

      dragHandle(resizers()[0]!, {from: 100, to: 350});

      // The first column is hidden, so the first handle is the second entry.
      expect(onColumnResize).toHaveBeenCalledWith(1, 250);
    });
  });

  it('leaves consumer-provided tracks alone when no columns are described', () => {
    renderWithTheme(
      <TableCore columns={[]} style={{gridTemplateColumns: '1fr 2fr'}}>
        <TableCore.Body>
          <TableCore.Status>No results</TableCore.Status>
        </TableCore.Body>
      </TableCore>
    );

    expect(gridTemplate()).toBe('1fr 2fr');
    expect(screen.getByRole('cell')).toHaveTextContent('No results');
  });
});

function renderWithTheme(ui: React.ReactElement) {
  return render(ui, {
    wrapper: ({children}) => <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>,
  });
}
