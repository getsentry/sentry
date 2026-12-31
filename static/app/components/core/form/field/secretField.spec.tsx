import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';

function TestForm() {
  const form = useScrapsForm({...defaultFormOptions, defaultValues: {apiKey: ''}});

  return (
    <form.AppForm form={form}>
      <form.AppField name="apiKey">
        {field => (
          <field.Layout.Row label="API Key">
            <field.Secret
              value={field.state.value}
              onChange={field.handleChange}
              trailingItems={<button type="button">Clear</button>}
            />
          </field.Layout.Row>
        )}
      </form.AppField>
    </form.AppForm>
  );
}

describe('SecretField', () => {
  it('masks the value until it is revealed', async () => {
    render(<TestForm />);

    const input = screen.getByLabelText('API Key');
    await userEvent.type(input, 'abc123');
    expect(input).toHaveValue('abc123');
    expect(input).toHaveAttribute('type', 'password');

    await userEvent.click(screen.getByRole('button', {name: 'Show secret'}));
    expect(input).toHaveAttribute('type', 'text');

    await userEvent.click(screen.getByRole('button', {name: 'Hide secret'}));
    expect(input).toHaveAttribute('type', 'password');
  });

  it('stays opted out of password managers while revealed', async () => {
    render(<TestForm />);

    const input = screen.getByLabelText('API Key');
    expect(input).toHaveAttribute('data-1p-ignore');
    expect(input).toHaveAttribute('autocomplete', 'new-password');

    await userEvent.click(screen.getByRole('button', {name: 'Show secret'}));
    expect(input).toHaveAttribute('data-1p-ignore');
    expect(input).toHaveAttribute('autocomplete', 'new-password');
  });

  it('renders trailing items next to the visibility toggle', () => {
    render(<TestForm />);

    expect(screen.getByRole('button', {name: 'Clear'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Show secret'})).toBeInTheDocument();
  });
});
