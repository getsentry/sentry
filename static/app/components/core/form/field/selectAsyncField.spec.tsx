import {queryOptions} from '@tanstack/react-query';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';

const FIRST_PAGE = [{value: 'apple', label: 'Apple'}];
const ALL_FRUIT = [
  ...FIRST_PAGE,
  {value: 'banana', label: 'Banana'},
  {value: 'cherry', label: 'Cherry'},
];

const searchFruit = jest.fn((search: string) =>
  Promise.resolve(
    search
      ? ALL_FRUIT.filter(({value}) => value.includes(search.toLowerCase()))
      : FIRST_PAGE
  )
);

const fruitQueryOptions = (search: string) =>
  queryOptions({queryKey: ['fruit', search], queryFn: () => searchFruit(search)});

function SingleForm() {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {fruit: null as string | null},
  });
  return (
    <form.AppForm form={form}>
      <form.AppField name="fruit">
        {field => (
          <field.Layout.Stack label="Fruit">
            <field.SelectAsync
              value={field.state.value}
              onChange={field.handleChange}
              queryOptions={fruitQueryOptions}
            />
          </field.Layout.Stack>
        )}
      </form.AppField>
    </form.AppForm>
  );
}

function MultipleForm({onChange}: {onChange: (value: string[]) => void}) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {fruit: [] as string[]},
  });
  return (
    <form.AppForm form={form}>
      <form.AppField name="fruit">
        {field => (
          <field.Layout.Stack label="Fruit">
            <field.SelectAsync
              multiple
              value={field.state.value}
              onChange={value => {
                field.handleChange(value);
                onChange(value);
              }}
              queryOptions={fruitQueryOptions}
            />
          </field.Layout.Stack>
        )}
      </form.AppField>
    </form.AppForm>
  );
}

describe('SelectAsyncField', () => {
  it('keeps an option picked from search results after the search resets', async () => {
    render(<SingleForm />);

    const input = screen.getByRole('combobox', {name: 'Fruit'});
    await userEvent.type(input, 'banana');
    await userEvent.click(await screen.findByRole('option', {name: 'Banana'}));

    // The unsearched options are back, and they do not include the picked one.
    await userEvent.click(input);
    expect(await screen.findByRole('option', {name: 'Apple'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'Banana'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Cherry'})).not.toBeInTheDocument();
  });

  it('keeps earlier picks when picking from another search', async () => {
    const onChange = jest.fn();
    render(<MultipleForm onChange={onChange} />);

    const input = screen.getByRole('combobox', {name: 'Fruit'});
    await userEvent.type(input, 'banana');
    await userEvent.click(await screen.findByRole('option', {name: 'Banana'}));
    await userEvent.type(input, 'cherry');
    await userEvent.click(await screen.findByRole('option', {name: 'Cherry'}));

    expect(onChange).toHaveBeenLastCalledWith(['banana', 'cherry']);
  });

  it('shows an error instead of an empty list when loading fails', async () => {
    searchFruit.mockRejectedValueOnce(new Error('GET /fruit/ 500'));
    render(<SingleForm />);

    expect(await screen.findByText('Unable to load options')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('combobox', {name: 'Fruit'}));
    await waitFor(() =>
      expect(screen.getByRole('status')).toHaveTextContent('Unable to load options')
    );
    expect(screen.queryByText('No options')).not.toBeInTheDocument();
  });
});
