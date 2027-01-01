import {z} from 'zod';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {DiagnosticsContextProvider} from '@sentry/scraps/diagnostics';
import {AutoSaveForm, defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';

import {RequestError} from 'sentry/utils/requestError/requestError';

const testSchema = z.object({testField: z.string()});

function createRequestError(responseJSON?: Record<string, unknown>): RequestError {
  const error = new RequestError('POST', '/test/', new Error('test'));
  if (responseJSON) {
    error.responseJSON = responseJSON;
  }
  return error;
}

async function renderFailedAutoSave(error: Error) {
  render(
    <AutoSaveForm
      name="testField"
      schema={testSchema}
      initialValue="initial"
      mutationOptions={{
        mutationFn: () => {
          throw error;
        },
      }}
    >
      {field => (
        <field.Layout.Row label="Name">
          <field.Input value={field.state.value} onChange={field.handleChange} />
          <field.Meta />
        </field.Layout.Row>
      )}
    </AutoSaveForm>
  );

  const input = screen.getByRole('textbox', {name: 'Name'});
  await userEvent.clear(input);
  await userEvent.type(input, 'new value');
  await userEvent.tab();
}

describe('SentryFormErrorProvider', () => {
  it('shows the fallback for other errors', async () => {
    await renderFailedAutoSave(new Error('network failure'));

    expect(await screen.findByText('Failed to save')).toBeInTheDocument();
  });

  it('shows a backend field error from RequestError', async () => {
    await renderFailedAutoSave(
      createRequestError({testField: ['This value is not allowed']})
    );

    expect(await screen.findByText('This value is not allowed')).toBeInTheDocument();
  });

  it('names the field when it is not in the form', async () => {
    await renderFailedAutoSave(
      createRequestError({unrelatedField: ['This error does not match a field']})
    );

    expect(
      await screen.findByText('unrelatedField: This error does not match a field')
    ).toBeInTheDocument();
  });

  it('shows the detail message from RequestError', async () => {
    await renderFailedAutoSave(
      createRequestError({detail: 'This account cannot make this change'})
    );

    expect(
      await screen.findByText('This account cannot make this change')
    ).toBeInTheDocument();
  });

  it('shows the fallback when RequestError has no response data', async () => {
    await renderFailedAutoSave(createRequestError());

    expect(await screen.findByText('Failed to save')).toBeInTheDocument();
  });
});

function SubmitForm({
  error,
  submitErrorMessage,
}: {
  error: Error;
  submitErrorMessage?: string;
}) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {testField: 'initial'},
    validators: {onDynamic: testSchema},
    onSubmit: () => Promise.reject(error),
  });

  return (
    <form.AppForm form={form} submitErrorMessage={submitErrorMessage}>
      <form.AppField name="testField">
        {field => (
          <field.Layout.Row label="Name">
            <field.Input value={field.state.value} onChange={field.handleChange} />
          </field.Layout.Row>
        )}
      </form.AppField>
      <form.SubmitButton>Save</form.SubmitButton>
    </form.AppForm>
  );
}

describe('AppForm submit errors', () => {
  it('shows what failed and the reason from the server', async () => {
    render(
      <SubmitForm
        error={createRequestError({detail: 'Too many tokens were created today.'})}
        submitErrorMessage="Unable to create token."
      />
    );
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(
      await screen.findByText(
        'Unable to create token. Too many tokens were created today.'
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Save'})).toBeEnabled();
  });

  it('shows only what failed when the server gives no reason', async () => {
    render(
      <SubmitForm
        error={createRequestError()}
        submitErrorMessage="Unable to create token."
      />
    );
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(await screen.findByText('Unable to create token.')).toBeInTheDocument();
  });

  it('shows validation errors on the field instead of in a toast', async () => {
    render(<SubmitForm error={createRequestError({testField: ['Already taken']})} />);
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    await waitFor(() =>
      expect(screen.getByRole('textbox', {name: 'Name'})).toBeInvalid()
    );
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('reports other errors and hides their message', async () => {
    const error = new TypeError('x is undefined');
    const captureException = jest.fn();
    render(
      <DiagnosticsContextProvider value={{captureException, logger: {error: jest.fn()}}}>
        <SubmitForm error={error} />
      </DiagnosticsContextProvider>
    );
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(await screen.findByText('Failed to save')).toBeInTheDocument();
    expect(screen.queryByText(/x is undefined/)).not.toBeInTheDocument();
    expect(captureException).toHaveBeenCalledWith(error);
  });
});
