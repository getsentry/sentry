import {render, screen, within} from 'sentry-test/reactTestingLibrary';

import {Options, type SerializedOption} from 'admin/views/options';

describe('Options', () => {
  it('shows each option with its value', async () => {
    const options: SerializedOption[] = [
      {name: 'example.enabled', fieldType: 'bool', value: false},
      {name: 'example.rate', fieldType: 'rate', value: 0.25},
    ];
    MockApiClient.addMockResponse({url: '/_admin/options/', body: options});

    render(<Options />);

    const boolRow = await screen.findByRole('row', {name: /example\.enabled/});
    expect(within(boolRow).getByText('false')).toBeInTheDocument();

    const rateRow = screen.getByRole('row', {name: /example\.rate/});
    expect(within(rateRow).getByText('0.25')).toBeInTheDocument();
    expect(within(rateRow).getByText('(25%)')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'edit'})).not.toBeInTheDocument();
  });
});
