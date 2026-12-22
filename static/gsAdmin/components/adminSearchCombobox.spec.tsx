import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {mockMatchMedia} from 'sentry-test/utils';

import {AdminSearchCombobox} from 'admin/components/adminSearchCombobox';

type Result = {id: string; name: string};

describe('AdminSearchCombobox', () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('keeps an empty menu closed on click but allows the keyboard to open it', async () => {
    render(
      <AdminSearchCombobox
        label="Users"
        getResultKey={(item: Result) => item.id}
        getResultSearchTerms={item => [item.name]}
        onSelectResult={jest.fn()}
        queryOptions={() => ({
          queryKey: ['admin-search-test'],
          queryFn: (): Promise<Result[]> => Promise.resolve([]),
          staleTime: Infinity,
        })}
        renderResult={item => item.name}
      />
    );
    const input = screen.getByRole('combobox', {name: 'Users'});

    await userEvent.click(input);
    expect(input).toHaveAttribute('aria-expanded', 'false');

    await userEvent.keyboard('{ArrowDown}');
    expect(input).toHaveAttribute('aria-expanded', 'true');
    expect(screen.queryByText('No results found')).not.toBeInTheDocument();

    await userEvent.keyboard('xyz');
    expect(await screen.findByText('No results found')).toBeInTheDocument();
  });

  it('opens an empty search on touch and lets the user choose a result', async () => {
    mockMatchMedia(true);
    const result = {id: '1', name: 'Alice'};
    const onSelectResult = jest.fn();
    const search = jest.fn(() => Promise.resolve([result]));
    render(
      <AdminSearchCombobox
        label="Users"
        getResultKey={(item: Result) => item.id}
        getResultSearchTerms={item => [item.name]}
        onSelectResult={onSelectResult}
        queryOptions={query => ({
          queryKey: ['admin-search-test', query],
          queryFn: search,
          staleTime: Infinity,
        })}
        renderResult={item => item.name}
      />
    );
    const user = userEvent.setup();
    const trigger = screen.getByRole('button', {name: 'Users'});
    await user.pointer({keys: '[TouchA]', target: trigger});

    const input = screen.getByRole('searchbox');
    expect(screen.queryByText('No results found')).not.toBeInTheDocument();
    expect(search).not.toHaveBeenCalled();

    await user.type(input, 'ali');
    const option = await screen.findByRole('option', {name: 'Alice'});
    await user.pointer({keys: '[TouchA]', target: option});
    expect(onSelectResult).toHaveBeenCalledWith(result);
  });

  it('queries and selects a result', async () => {
    const result: Result = {id: '1', name: 'Alice'};
    const onSelectResult = jest.fn<void, [Result]>();
    render(
      <AdminSearchCombobox
        label="Users"
        placeholder="Query users"
        getResultKey={item => item.id}
        getResultSearchTerms={item => [item.name]}
        onSelectResult={onSelectResult}
        queryOptions={query => ({
          queryKey: ['admin-search-test', query],
          queryFn: () => Promise.resolve([result]),
          staleTime: Infinity,
        })}
        renderResult={item => item.name}
      />
    );
    const user = userEvent.setup();
    const input = screen.getByRole('combobox', {name: 'Users'});

    await user.type(input, 'ali');
    expect(await screen.findByText('Alice')).toBeInTheDocument();

    await user.click(screen.getByText('Alice'));
    expect(onSelectResult).toHaveBeenCalledWith(result);
  });
});
