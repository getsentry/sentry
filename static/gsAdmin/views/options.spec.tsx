import {render, screen, within} from 'sentry-test/reactTestingLibrary';

import {Options, type SerializedOption} from 'admin/views/options';

describe('Options', () => {
  it('shows a single option and every member of a group with their values', async () => {
    const group = {name: 'sampling'};
    const options: SerializedOption[] = [
      {name: 'standalone', fieldType: 'bool', value: false},
      {
        name: 'sampling.enabled',
        fieldType: 'bool',
        value: true,
        groupingInfo: {...group, order: 0},
      },
      {
        name: 'sampling.rate',
        fieldType: 'rate',
        value: 0.25,
        groupingInfo: {...group, order: 1},
      },
    ];
    MockApiClient.addMockResponse({url: '/_admin/options/', body: options});

    render(<Options />);

    const standaloneRow = await screen.findByRole('row', {name: /standalone/});
    expect(within(standaloneRow).getByText('false')).toBeInTheDocument();

    const groupRow = screen.getByRole('row', {name: /^sampling/});
    expect(within(groupRow).getByText('sampling.enabled')).toBeInTheDocument();
    expect(within(groupRow).getByText('true')).toBeInTheDocument();
    expect(within(groupRow).getByText('sampling.rate')).toBeInTheDocument();
    expect(within(groupRow).getByText('0.25')).toBeInTheDocument();
    expect(within(groupRow).getByText('(25%)')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'edit'})).not.toBeInTheDocument();
  });
});
