import {InstallWizardFixture} from 'sentry-fixture/installWizard';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {ConfigStore} from 'sentry/stores/configStore';
import InstallWizard from 'sentry/views/admin/installWizard';

const requiredField = {required: true, disabled: false, allowEmpty: false, isSet: false};

describe('InstallWizard', () => {
  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: '/internal/options/',
      match: [MockApiClient.matchQuery({query: 'is:required'})],
      body: InstallWizardFixture(),
    });
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('renders every enabled option when all are set', async () => {
    render(<InstallWizard onConfigured={jest.fn()} />);

    expect(await screen.findByRole('textbox', {name: 'Admin Email'})).toHaveValue(
      ConfigStore.get('user').email
    );
    expect(screen.getByRole('textbox', {name: 'SMTP Host'})).toHaveValue('localhost');
    expect(
      screen.getByRole('checkbox', {name: 'Use STARTTLS? (exclusive with SSL)'})
    ).not.toBeChecked();
    expect(screen.queryByRole('textbox', {name: 'Root URL'})).not.toBeInTheDocument();
  });

  it('selects sending contact information by default', async () => {
    render(<InstallWizard onConfigured={jest.fn()} />);

    expect(
      await screen.findByRole('radio', {
        name: 'Send my contact information along with usage statistics',
      })
    ).toBeChecked();
    expect(
      screen.getByRole('radio', {name: 'Please keep my usage information anonymous'})
    ).not.toBeChecked();
    expect(screen.getByText('Usage Statistics').parentElement).toHaveTextContent(
      'Usage Statistics(required)'
    );
  });
  it('preserves stored settings when all options are set', async () => {
    const options = InstallWizardFixture();
    const storedValues = {
      'system.admin-email': 'admin@example.com',
      'mail.from': 'root@localhost',
      'mail.host': 'smtp.example.com',
      'mail.port': 587,
      'mail.username': 'smtp-user',
      'mail.password': 'example-password',
      'mail.use-tls': true,
      'mail.use-ssl': false,
      'beacon.record_cpu_ram_usage': false,
      'auth.allow-registration': true,
    };
    for (const [key, value] of Object.entries(storedValues)) {
      options[key] = {field: {...requiredField, allowEmpty: true, isSet: true}, value};
    }
    MockApiClient.addMockResponse({
      url: '/internal/options/',
      match: [MockApiClient.matchQuery({query: 'is:required'})],
      body: options,
    });
    const saveRequest = MockApiClient.addMockResponse({
      url: '/internal/options/',
      method: 'PUT',
    });
    const onConfigured = jest.fn();

    render(<InstallWizard onConfigured={onConfigured} />);

    expect(await screen.findByRole('textbox', {name: 'SMTP Host'})).toHaveValue(
      'smtp.example.com'
    );
    expect(screen.getByRole('textbox', {name: 'SMTP Password'})).toHaveValue(
      'example-password'
    );
    await userEvent.click(
      screen.getByRole('radio', {name: 'Please keep my usage information anonymous'})
    );
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    await waitFor(() => expect(onConfigured).toHaveBeenCalled());
    expect(saveRequest).toHaveBeenCalledWith(
      '/internal/options/',
      expect.objectContaining({
        data: {
          ...storedValues,
          'mail.port': '587',
          'beacon.record_cpu_ram_usage': 'false',
          'beacon.anonymous': 'true',
        },
      })
    );
  });

  it('shows the stored Usage Statistics choice', async () => {
    MockApiClient.addMockResponse({
      url: '/internal/options/',
      match: [MockApiClient.matchQuery({query: 'is:required'})],
      body: InstallWizardFixture({
        'beacon.anonymous': {
          field: {required: true, disabled: false, allowEmpty: true, isSet: true},
          value: true,
        },
      }),
    });
    render(<InstallWizard onConfigured={jest.fn()} />);
    expect(
      await screen.findByRole('radio', {
        name: 'Please keep my usage information anonymous',
      })
    ).toBeChecked();
  });
  it('saves wizard defaults for unset options', async () => {
    MockApiClient.addMockResponse({
      url: '/internal/options/',
      match: [MockApiClient.matchQuery({query: 'is:required'})],
      body: InstallWizardFixture({
        // Unset options report their type's empty default.
        'beacon.anonymous': {
          field: {required: true, disabled: false, allowEmpty: true, isSet: false},
          value: false,
        },
        'beacon.record_cpu_ram_usage': {
          field: {required: true, disabled: false, allowEmpty: true, isSet: false},
          value: false,
        },
        'system.admin-email': {field: requiredField, value: ''},
      }),
    });
    const saveRequest = MockApiClient.addMockResponse({
      url: '/internal/options/',
      method: 'PUT',
    });
    const onConfigured = jest.fn();

    render(<InstallWizard onConfigured={onConfigured} />);

    expect((await screen.findByText('RAM/CPU usage')).parentElement).toHaveTextContent(
      'RAM/CPU usage(required)'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    await waitFor(() => expect(onConfigured).toHaveBeenCalled());
    expect(saveRequest).toHaveBeenCalledWith(
      '/internal/options/',
      expect.objectContaining({
        data: {
          'beacon.anonymous': 'false',
          'beacon.record_cpu_ram_usage': 'true',
          'system.admin-email': ConfigStore.get('user').email,
        },
      })
    );
  });
  it('saves only the missing options and calls onConfigured', async () => {
    MockApiClient.addMockResponse({
      url: '/internal/options/',
      match: [MockApiClient.matchQuery({query: 'is:required'})],
      body: InstallWizardFixture({
        'mail.host': {field: requiredField, value: 'smtp.example.com'},
        'beacon.anonymous': {
          field: {required: true, disabled: false, allowEmpty: true, isSet: false},
        },
      }),
    });
    const saveRequest = MockApiClient.addMockResponse({
      url: '/internal/options/',
      method: 'PUT',
    });
    const onConfigured = jest.fn();

    render(<InstallWizard onConfigured={onConfigured} />);

    expect(await screen.findByRole('textbox', {name: 'SMTP Host'})).toHaveValue(
      'smtp.example.com'
    );
    expect(screen.queryByRole('textbox', {name: 'Admin Email'})).not.toBeInTheDocument();

    await userEvent.click(
      screen.getByRole('radio', {name: 'Please keep my usage information anonymous'})
    );
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    await waitFor(() => expect(onConfigured).toHaveBeenCalled());
    expect(saveRequest).toHaveBeenCalledWith(
      '/internal/options/',
      expect.objectContaining({
        method: 'PUT',
        query: {query: 'is:required'},
        data: {'mail.host': 'smtp.example.com', 'beacon.anonymous': 'true'},
      })
    );
  });

  it.each([
    ['not-a-url', 'https://sentry.example.com'],
    ['ftp://sentry.example.com', 'http://sentry.example.com'],
  ])('rejects Root URL %s and allows correction to %s', async (invalidUrl, validUrl) => {
    MockApiClient.addMockResponse({
      url: '/internal/options/',
      match: [MockApiClient.matchQuery({query: 'is:required'})],
      body: InstallWizardFixture({
        'system.url-prefix': {field: requiredField, value: invalidUrl},
      }),
    });
    const saveRequest = MockApiClient.addMockResponse({
      url: '/internal/options/',
      method: 'PUT',
    });
    const onConfigured = jest.fn();

    render(<InstallWizard onConfigured={onConfigured} />);

    const input = await screen.findByRole('textbox', {name: 'Root URL'});
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    expect(
      await screen.findByText('Enter a valid HTTP or HTTPS URL')
    ).toBeInTheDocument();
    expect(saveRequest).not.toHaveBeenCalled();

    await userEvent.clear(input);
    await userEvent.type(input, validUrl);
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    await waitFor(() => expect(onConfigured).toHaveBeenCalled());
    expect(saveRequest).toHaveBeenCalledWith(
      '/internal/options/',
      expect.objectContaining({data: {'system.url-prefix': validUrl}})
    );
  });

  it.each(['root@localhost', 'sentry@localhost', 'sentry@127.0.0.1'])(
    'accepts %s as the From address after correcting an invalid email',
    async fromAddress => {
      MockApiClient.addMockResponse({
        url: '/internal/options/',
        match: [MockApiClient.matchQuery({query: 'is:required'})],
        body: InstallWizardFixture({
          'mail.from': {field: requiredField, value: 'invalid-email'},
        }),
      });
      const saveRequest = MockApiClient.addMockResponse({
        url: '/internal/options/',
        method: 'PUT',
      });
      const onConfigured = jest.fn();

      render(<InstallWizard onConfigured={onConfigured} />);

      const input = await screen.findByRole('textbox', {name: 'Email From'});
      await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

      expect(await screen.findByText('Enter a valid email address')).toBeInTheDocument();
      expect(saveRequest).not.toHaveBeenCalled();

      await userEvent.clear(input);
      await userEvent.type(input, fromAddress);
      await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

      await waitFor(() => expect(onConfigured).toHaveBeenCalled());
      expect(saveRequest).toHaveBeenCalledWith(
        '/internal/options/',
        expect.objectContaining({data: {'mail.from': fromAddress}})
      );
    }
  );

  it('shows an error and stays open when saving fails', async () => {
    jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url: '/internal/options/',
      method: 'PUT',
      statusCode: 500,
      body: {},
    });
    const onConfigured = jest.fn();

    render(<InstallWizard onConfigured={onConfigured} />);

    await userEvent.click(await screen.findByRole('button', {name: 'Continue'}));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(onConfigured).not.toHaveBeenCalled();
  });

  it('does not save while a required option is empty', async () => {
    MockApiClient.addMockResponse({
      url: '/internal/options/',
      match: [MockApiClient.matchQuery({query: 'is:required'})],
      body: InstallWizardFixture({'mail.host': {field: requiredField, value: ''}}),
    });
    const saveRequest = MockApiClient.addMockResponse({
      url: '/internal/options/',
      method: 'PUT',
    });

    render(<InstallWizard onConfigured={jest.fn()} />);

    await userEvent.clear(await screen.findByRole('textbox', {name: 'SMTP Host'}));
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    expect(await screen.findByText('Enter a value')).toBeInTheDocument();
    expect(saveRequest).not.toHaveBeenCalled();
  });

  it('does not save while a required option is only whitespace', async () => {
    MockApiClient.addMockResponse({
      url: '/internal/options/',
      match: [MockApiClient.matchQuery({query: 'is:required'})],
      body: InstallWizardFixture({'mail.host': {field: requiredField, value: ''}}),
    });
    const saveRequest = MockApiClient.addMockResponse({
      url: '/internal/options/',
      method: 'PUT',
    });

    render(<InstallWizard onConfigured={jest.fn()} />);

    const host = await screen.findByRole('textbox', {name: 'SMTP Host'});
    await userEvent.clear(host);
    await userEvent.type(host, '   ');
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    expect(await screen.findByText('Enter a value')).toBeInTheDocument();
    expect(saveRequest).not.toHaveBeenCalled();
  });

  it('does not save a non-numeric SMTP port', async () => {
    MockApiClient.addMockResponse({
      url: '/internal/options/',
      match: [MockApiClient.matchQuery({query: 'is:required'})],
      body: InstallWizardFixture({'mail.port': {field: requiredField, value: ''}}),
    });
    const saveRequest = MockApiClient.addMockResponse({
      url: '/internal/options/',
      method: 'PUT',
    });

    render(<InstallWizard onConfigured={jest.fn()} />);

    const port = await screen.findByRole('textbox', {name: 'SMTP Port'});
    await userEvent.clear(port);
    await userEvent.type(port, 'abc');
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    expect(await screen.findByText('Enter a port number')).toBeInTheDocument();
    expect(saveRequest).not.toHaveBeenCalled();
  });

  it('skips a required option it has no field for', async () => {
    MockApiClient.addMockResponse({
      url: '/internal/options/',
      match: [MockApiClient.matchQuery({query: 'is:required'})],
      body: {
        'mail.host': {field: requiredField, value: 'smtp.example.com'},
        'unknown.option': {field: requiredField, value: ''},
      },
    });
    const saveRequest = MockApiClient.addMockResponse({
      url: '/internal/options/',
      method: 'PUT',
    });

    render(<InstallWizard onConfigured={jest.fn()} />);

    expect(await screen.findByRole('textbox', {name: 'SMTP Host'})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    await waitFor(() =>
      expect(saveRequest).toHaveBeenCalledWith(
        '/internal/options/',
        expect.objectContaining({data: {'mail.host': 'smtp.example.com'}})
      )
    );
  });
});
