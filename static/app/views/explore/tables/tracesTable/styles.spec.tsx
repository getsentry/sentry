import {render, screen} from 'sentry-test/reactTestingLibrary';

import {Table} from '@sentry/scraps/table';

import {BreakdownCell} from './styles';

describe('trace table cells', () => {
  it('renders a table cell without forwarding highlightedSliceName', () => {
    render(
      <Table>
        <Table.Row>
          <BreakdownCell aria-label="Span breakdown" highlightedSliceName="database">
            Breakdown
          </BreakdownCell>
        </Table.Row>
      </Table>
    );

    const cell = screen.getByRole('cell', {name: 'Span breakdown'});
    expect(cell.tagName).toBe('TD');
    expect(cell).not.toHaveAttribute('highlightedSliceName');
  });
});
