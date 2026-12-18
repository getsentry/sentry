import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {FieldKind} from 'sentry/utils/fields/types';
import type {SearchBarData} from 'sentry/views/dashboards/datasetConfig/base';
import {WidgetType, type GlobalFilter} from 'sentry/views/dashboards/types';

import {NumericFilterSelector} from './numericFilterSelector';

describe('NumericFilterSelector', () => {
  const mockSearchBarData: SearchBarData = {
    getFilterKeySections: () => [],
    getFilterKeys: () => ({}),
    getTagValues: () => Promise.resolve([]),
  };

  it('shows the filter key description in the menu title when the key has one', async () => {
    const globalFilter: GlobalFilter = {
      dataset: WidgetType.SPANS,
      tag: {key: 'span.duration', name: 'Span Duration', kind: FieldKind.MEASUREMENT},
      value: 'span.duration:>100',
    };

    render(
      <NumericFilterSelector
        globalFilter={globalFilter}
        searchBarData={mockSearchBarData}
        onUpdateFilter={jest.fn()}
        onRemoveFilter={jest.fn()}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /^span\.duration/}));
    await userEvent.hover(screen.getByRole('img', {name: 'More information'}));

    expect(
      await screen.findByText('The total time taken by the span')
    ).toBeInTheDocument();
  });
});
