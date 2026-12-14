import type {ReactElement} from 'react';
import {ThemeProvider} from '@emotion/react';
import {render as rtlRender, screen, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import {Table} from '@sentry/scraps/table';
import {lightTheme} from '@sentry/scraps/theme';

function render(ui: ReactElement) {
  return rtlRender(<ThemeProvider theme={lightTheme}>{ui}</ThemeProvider>);
}

describe('Table', () => {
  it('renders headers and cells', () => {
    render(
      <Table
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>A</Table.HeaderCell>
            <Table.HeaderCell>B</Table.HeaderCell>
            <Table.HeaderCell>C</Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        <Table.Row data-test-id="row-1">
          <Table.RowCell>0</Table.RowCell>
          <Table.RowCell>1</Table.RowCell>
          <Table.RowCell>2</Table.RowCell>
        </Table.Row>
        <Table.Row data-test-id="row-2">
          <Table.RowCell>3</Table.RowCell>
          <Table.RowCell>4</Table.RowCell>
          <Table.RowCell>5</Table.RowCell>
        </Table.Row>
      </Table>
    );

    expect(screen.getByRole('columnheader', {name: 'A'})).toBeInTheDocument();
    expect(screen.getByRole('columnheader', {name: 'B'})).toBeInTheDocument();
    expect(screen.getByRole('columnheader', {name: 'C'})).toBeInTheDocument();

    const row1 = screen.getByTestId('row-1');
    expect(within(row1).getByRole('cell', {name: '0'})).toBeInTheDocument();
    expect(within(row1).getByRole('cell', {name: '1'})).toBeInTheDocument();
    expect(within(row1).getByRole('cell', {name: '2'})).toBeInTheDocument();

    const row2 = screen.getByTestId('row-2');
    expect(within(row2).getByRole('cell', {name: '3'})).toBeInTheDocument();
    expect(within(row2).getByRole('cell', {name: '4'})).toBeInTheDocument();
    expect(within(row2).getByRole('cell', {name: '5'})).toBeInTheDocument();
  });

  it('announces the sort direction when a column is sorted', () => {
    render(
      <Table
        header={
          <Table.HeaderRow>
            <Table.HeaderCell sort="asc" handleSortClick={jest.fn()}>
              A
            </Table.HeaderCell>
            <Table.HeaderCell handleSortClick={jest.fn()}>B</Table.HeaderCell>
          </Table.HeaderRow>
        }
      />
    );

    expect(screen.getByRole('columnheader', {name: 'A'})).toHaveAttribute(
      'aria-sort',
      'ascending'
    );
    expect(screen.getByRole('columnheader', {name: 'B'})).not.toHaveAttribute(
      'aria-sort'
    );
  });

  it('sorts when a sortable header is clicked', async () => {
    const handleSortClick = jest.fn();
    render(
      <Table
        header={
          <Table.HeaderRow>
            <Table.HeaderCell handleSortClick={handleSortClick}>A</Table.HeaderCell>
          </Table.HeaderRow>
        }
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'A'}));

    expect(handleSortClick).toHaveBeenCalledTimes(1);
  });

  it('renders a sortable header as a button inside a real column header', () => {
    render(
      <Table
        header={
          <Table.HeaderRow>
            <Table.HeaderCell handleSortClick={jest.fn()}>A</Table.HeaderCell>
          </Table.HeaderRow>
        }
      />
    );

    const header = screen.getByRole('columnheader', {name: 'A'});

    expect(header.tagName).toBe('TH');
    expect(within(header).getByRole('button', {name: 'A'})).toBeInTheDocument();
  });

  it('does not forward the header alignment to the DOM', () => {
    render(
      <Table
        header={
          <Table.HeaderRow>
            <Table.HeaderCell align="center">A</Table.HeaderCell>
          </Table.HeaderRow>
        }
      />
    );

    const header = screen.getByRole('columnheader', {name: 'A'});

    expect(header).not.toHaveAttribute('align');
  });

  it('renders a single spanning cell when given a full width row', () => {
    render(
      <Table
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>A</Table.HeaderCell>
            <Table.HeaderCell>B</Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        <Table.FullWidthRow data-test-id="banner">Banner</Table.FullWidthRow>
      </Table>
    );

    const row = screen.getByTestId('banner');

    expect(within(row).getAllByRole('cell')).toHaveLength(1);
    expect(within(row).getByRole('cell', {name: 'Banner'})).toBeInTheDocument();
  });

  it('renders a loading indicator in a spanning cell when loading', () => {
    render(
      <Table
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>A</Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        <Table.Loading />
      </Table>
    );

    const cell = screen.getByRole('cell');

    expect(within(cell).getByTestId('loading-indicator')).toBeInTheDocument();
  });

  it('renders a retryable error in a spanning cell when errored', async () => {
    const onRetry = jest.fn();
    render(
      <Table
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>A</Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        <Table.Error message="Failed to load" onRetry={onRetry} />
      </Table>
    );
    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));

    expect(screen.getByText('Failed to load')).toBeInTheDocument();
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('renders the empty state as a cell when there are no rows', () => {
    render(
      <Table
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>A</Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        <Table.Empty>No results</Table.Empty>
      </Table>
    );

    expect(screen.getByRole('cell', {name: 'No results'})).toBeInTheDocument();
    expect(
      screen.queryByRole('columnheader', {name: 'No results'})
    ).not.toBeInTheDocument();
  });

  it('renders children as the table sections when given custom sections', () => {
    render(
      <Table customSections>
        <Table.Head>
          <Table.HeaderRow>
            <Table.HeaderCell>A</Table.HeaderCell>
          </Table.HeaderRow>
        </Table.Head>
        <Table.Body data-test-id="pinned">
          <Table.Row>
            <Table.RowCell>Pinned</Table.RowCell>
          </Table.Row>
        </Table.Body>
        <Table.Body data-test-id="rows">
          <Table.Row>
            <Table.RowCell>Row</Table.RowCell>
          </Table.Row>
        </Table.Body>
      </Table>
    );

    expect(screen.getAllByRole('rowgroup')).toHaveLength(3);
    expect(
      within(screen.getByTestId('pinned')).getByRole('cell', {name: 'Pinned'})
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId('rows')).getByRole('cell', {name: 'Row'})
    ).toBeInTheDocument();
  });

  it('renders only a body when no header is given', () => {
    render(
      <Table>
        <Table.Row>
          <Table.RowCell>Row</Table.RowCell>
        </Table.Row>
      </Table>
    );

    expect(screen.getAllByRole('rowgroup')).toHaveLength(1);
    expect(screen.queryByRole('columnheader')).not.toBeInTheDocument();
  });

  it('renders resize handles only for columns that opt in', () => {
    render(
      <Table
        columns={[{key: 'a', resizable: true}, {key: 'b'}, {key: 'c'}]}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell columnIndex={0}>A</Table.HeaderCell>
            <Table.HeaderCell columnIndex={1}>B</Table.HeaderCell>
            <Table.HeaderCell columnIndex={2}>C</Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        <Table.Row>
          <Table.RowCell>0</Table.RowCell>
          <Table.RowCell>1</Table.RowCell>
          <Table.RowCell>2</Table.RowCell>
        </Table.Row>
      </Table>
    );

    expect(screen.getAllByRole('separator')).toHaveLength(1);
  });

  it('passes the row element to a ref when given a callback ref', () => {
    const ref = jest.fn();

    render(
      <Table>
        <Table.Row ref={ref}>
          <Table.RowCell>Row</Table.RowCell>
        </Table.Row>
      </Table>
    );

    expect(ref).toHaveBeenCalledWith(screen.getByRole('row'));
  });

  it('passes the header element to a ref when given a custom header cell', () => {
    const ref = jest.fn();

    render(
      <Table
        header={
          <Table.HeaderRow>
            <Table.CustomHeaderCell ref={ref}>Timeline</Table.CustomHeaderCell>
          </Table.HeaderRow>
        }
      />
    );

    const header = screen.getByRole('columnheader', {name: 'Timeline'});

    expect(header).toHaveAttribute('scope', 'col');
    expect(ref).toHaveBeenCalledWith(header);
  });
});
