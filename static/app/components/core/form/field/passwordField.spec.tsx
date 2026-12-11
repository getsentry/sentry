import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';

interface TestFormProps {
  allowShowHide?: boolean;
  defaultValue?: string;
  disabled?: boolean | string;
  label?: string;
  showStrength?: boolean;
}

function TestForm({
  allowShowHide,
  defaultValue = '',
  disabled,
  label = 'Password',
  showStrength,
}: TestFormProps) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {password: defaultValue},
  });

  return (
    <form.AppForm form={form}>
      <form.AppField name="password">
        {field => (
          <field.Layout.Row label={label}>
            <field.Password
              value={field.state.value}
              onChange={field.handleChange}
              disabled={disabled}
              allowShowHide={allowShowHide}
              showStrength={showStrength}
            />
          </field.Layout.Row>
        )}
      </form.AppField>
    </form.AppForm>
  );
}

describe('PasswordField', () => {
  it('renders as a password input by default', () => {
    render(<TestForm />);

    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password');
  });

  it('shows password when toggle is clicked', async () => {
    render(<TestForm />);

    const input = screen.getByLabelText('Password');
    expect(input).toHaveAttribute('type', 'password');

    await userEvent.click(screen.getByRole('button', {name: 'Show password'}));

    expect(input).toHaveAttribute('type', 'text');
  });

  it('hides password when toggle is clicked again', async () => {
    render(<TestForm />);

    const input = screen.getByLabelText('Password');

    await userEvent.click(screen.getByRole('button', {name: 'Show password'}));
    expect(input).toHaveAttribute('type', 'text');

    await userEvent.click(screen.getByRole('button', {name: 'Hide password'}));
    expect(input).toHaveAttribute('type', 'password');
  });

  it('updates aria-label on toggle button when visibility changes', async () => {
    render(<TestForm />);

    expect(screen.getByRole('button', {name: 'Show password'})).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Show password'}));

    expect(screen.getByRole('button', {name: 'Hide password'})).toBeInTheDocument();
  });

  it('accepts typed input', async () => {
    render(<TestForm />);

    await userEvent.type(screen.getByLabelText('Password'), 'secret123');

    expect(screen.getByLabelText('Password')).toHaveValue('secret123');
  });
});

describe('PasswordField allowShowHide', () => {
  it('hides the visibility toggle when allowShowHide is false', () => {
    render(<TestForm allowShowHide={false} />);

    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password');
    expect(screen.queryByRole('button', {name: 'Show password'})).not.toBeInTheDocument();
  });
});

describe('PasswordField strength', () => {
  it('does not show a strength meter by default', () => {
    render(<TestForm />);

    expect(
      screen.queryByRole('progressbar', {name: 'Password strength'})
    ).not.toBeInTheDocument();
  });

  it('grades the password as it is typed', async () => {
    render(<TestForm showStrength />);

    await userEvent.type(
      screen.getByLabelText('Password'),
      'correct-horse-battery-staple'
    );

    await waitFor(() =>
      expect(
        screen.getByRole('progressbar', {name: 'Password strength'})
      ).toHaveAttribute('aria-valuetext', 'Very Strong')
    );
  });

  it('shows the meter only while the field has a value', async () => {
    render(<TestForm showStrength />);

    expect(
      screen.queryByRole('progressbar', {name: 'Password strength'})
    ).not.toBeInTheDocument();

    await userEvent.type(screen.getByLabelText('Password'), 'a');
    expect(
      await screen.findByRole('progressbar', {name: 'Password strength'})
    ).toBeInTheDocument();

    await userEvent.clear(screen.getByLabelText('Password'));
    await waitFor(() =>
      expect(
        screen.queryByRole('progressbar', {name: 'Password strength'})
      ).not.toBeInTheDocument()
    );
  });
});

describe('PasswordField disabled', () => {
  it('is disabled when disabled prop is true', () => {
    render(<TestForm disabled />);

    expect(screen.getByLabelText('Password')).toBeDisabled();
  });

  it('shows lock icon with tooltip when disabled is a string', async () => {
    render(<TestForm disabled="Password changes are not allowed" />);

    expect(screen.getByLabelText('Password')).toBeDisabled();

    // Lock icon should be visible
    const lockIcon = screen.getByRole('img', {name: 'Disabled'});
    expect(lockIcon).toBeInTheDocument();

    // Hover on the lock icon to trigger tooltip
    await userEvent.hover(lockIcon);

    expect(
      await screen.findByText('Password changes are not allowed')
    ).toBeInTheDocument();
  });
});
