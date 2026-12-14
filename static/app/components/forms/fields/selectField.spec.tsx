import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {SelectField} from './selectField';

describe('SelectField', () => {
  it('uses the placeholder for an empty selection and only lists real options', async () => {
    const onChange = jest.fn();
    render(
      <SelectField
        name="fruit"
        label="Fruit"
        value={null}
        placeholder="Choose fruit"
        options={[
          {value: 'apple', label: 'Apple'},
          {value: 'cherry', label: 'Cherry'},
        ]}
        onChange={onChange}
      />
    );

    expect(screen.getByText('Choose fruit')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('combobox', {name: 'Fruit'}));
    expect(screen.getAllByRole('option')).toHaveLength(2);
    await userEvent.click(screen.getByRole('option', {name: 'Apple'}));
    expect(onChange).toHaveBeenCalledWith('apple', expect.anything());
  });

  it('shows field errors in the indicators and retains the clear control', async () => {
    const onChange = jest.fn();
    const {rerender} = render(
      <SelectField
        name="fruit"
        label="Fruit"
        value="apple"
        options={[{value: 'apple', label: 'Apple'}]}
        allowClear
        error="Invalid fruit"
        onChange={onChange}
      />
    );

    expect(await screen.findByText('Invalid fruit')).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('Clear choices'));
    expect(onChange).toHaveBeenCalledWith(null, expect.anything());

    rerender(
      <SelectField
        name="fruit"
        label="Fruit"
        value="apple"
        options={[{value: 'apple', label: 'Apple'}]}
        allowClear
        error="Invalid fruit"
        hideControlState
      />
    );

    expect(screen.queryByText('Invalid fruit')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Clear choices')).toBeInTheDocument();
  });

  it('returns the selected raw value', async () => {
    const onChange = jest.fn();
    render(
      <SelectField
        name="fruit"
        label="Fruit"
        value="apple"
        options={[
          {value: 'apple', label: 'Apple'},
          {value: 'cherry', label: 'Cherry'},
        ]}
        onChange={onChange}
      />
    );

    expect(screen.getByText('Apple')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('combobox', {name: 'Fruit'}));
    await userEvent.click(screen.getByRole('option', {name: 'Cherry'}));

    expect(onChange).toHaveBeenCalledWith('cherry', expect.anything());
  });

  it('supports creatable fields without predefined choices', () => {
    render(<SelectField name="tag" label="Tag" creatable value="New tag" />);

    expect(screen.getByText('New tag')).toBeInTheDocument();
  });
});
