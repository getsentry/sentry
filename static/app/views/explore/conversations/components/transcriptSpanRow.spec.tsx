import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {TranscriptSpanRow} from './transcriptSpanRow';

describe('TranscriptSpanRow', () => {
  it('selects the span when clicked', async () => {
    const onSelect = jest.fn();
    render(
      <TranscriptSpanRow
        ariaLabel="Select tool call search"
        isSelected={false}
        meta={null}
        tag="search"
        onSelect={onSelect}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Select tool call search'}));
    expect(onSelect).toHaveBeenCalledTimes(1);
  });

  it('renders as plain content without a select handler', () => {
    render(
      <TranscriptSpanRow
        ariaLabel="Select tool call search"
        isSelected={false}
        meta={null}
        tag="search"
        preview="query"
      />
    );

    expect(screen.getByText('search')).toBeInTheDocument();
    expect(screen.getByText('query')).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});
