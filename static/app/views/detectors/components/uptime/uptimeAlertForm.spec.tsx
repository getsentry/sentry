import {ActorFixture} from 'sentry-fixture/actor';
import {MemberFixture} from 'sentry-fixture/member';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {TeamFixture} from 'sentry-fixture/team';
import {UptimeRuleFixture} from 'sentry-fixture/uptimeRule';

import {
  fireEvent,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {toast} from '@sentry/scraps/toast';

import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';

import {UptimeComparisonType, UptimeOpType, type UptimeAssertion} from './types';
import {UptimeAlertForm} from './uptimeAlertForm';

describe('Uptime Alert Form', () => {
  const organization = OrganizationFixture();
  const project = ProjectFixture({environments: ['prod', 'dev']});
  const ruleEndpoint = (ruleId: string) =>
    `/projects/${organization.slug}/${project.slug}/uptime/${ruleId}/`;

  beforeEach(() => {
    OrganizationStore.onUpdate(organization);
    ProjectsStore.loadInitialData([project]);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/members/',
      body: [MemberFixture()],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/teams/',
      body: [TeamFixture()],
    });
  });

  function input(name: string) {
    return screen.getByRole('textbox', {name});
  }

  function numberInput(name: string) {
    return screen.getByRole('spinbutton', {name});
  }

  it('renders existing rule', async () => {
    const rule = UptimeRuleFixture({
      name: 'Existing Rule',
      environment: 'prod',
      projectSlug: project.slug,
      url: 'https://existing-url.com',
      method: 'POST',
      headers: [
        ['X-Test1', 'value 1'],
        ['X-Test2', 'value 2'],
      ],
      body: '{"key": "value"}',
      traceSampling: true,
      timeoutMs: 7500,
      owner: ActorFixture(),
      downtimeThreshold: 4,
      recoveryThreshold: 2,
    });
    render(<UptimeAlertForm rule={rule} handleDelete={jest.fn()} />, {organization});
    await screen.findByText('Configure Request');

    expect(screen.getByText(project.slug)).toBeInTheDocument();
    expect(input('Uptime rule name')).toHaveValue('Existing Rule');
    expect(input('URL')).toHaveValue('https://existing-url.com');
    expect(input('Body')).toHaveValue('{"key": "value"}');
    expect(input('Name of header 1')).toHaveValue('X-Test1');
    expect(input('Name of header 2')).toHaveValue('X-Test2');
    expect(input('Value of X-Test1')).toHaveValue('value 1');
    expect(input('Value of X-Test2')).toHaveValue('value 2');
    await selectEvent.openMenu(screen.getByRole('combobox', {name: 'Method'}));
    expect(screen.getByRole('option', {name: 'POST'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    await selectEvent.openMenu(screen.getByRole('combobox', {name: 'Environment'}));
    expect(screen.getByRole('option', {name: 'prod'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(screen.getByRole('checkbox', {name: 'Allow Sampling'})).toBeChecked();
    expect(screen.getByRole('slider', {name: 'Timeout'})).toHaveValue('7.5');
    expect(numberInput('Failure Tolerance')).toHaveValue(4);
    expect(numberInput('Recovery Tolerance')).toHaveValue(2);
  });

  it('saves a simple edit and navigates to the rule details', async () => {
    const rule = UptimeRuleFixture({
      name: 'Existing Rule',
      projectSlug: project.slug,
      url: 'https://existing-url.com',
      owner: ActorFixture(),
    });
    const {router} = render(<UptimeAlertForm rule={rule} handleDelete={jest.fn()} />, {
      organization,
    });
    await screen.findByText('Configure Request');

    await userEvent.type(input('URL'), '/test');

    const updateMock = MockApiClient.addMockResponse({
      url: ruleEndpoint(rule.id),
      method: 'PUT',
      body: rule,
    });

    await userEvent.click(screen.getByRole('button', {name: 'Save Rule'}));

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        ruleEndpoint(rule.id),
        expect.objectContaining({
          data: expect.objectContaining({url: 'https://existing-url.com/test'}),
        })
      )
    );
    await waitFor(() =>
      expect(router.location.pathname).toBe(
        `/organizations/${organization.slug}/issues/alerts/rules/uptime/${project.slug}/${rule.id}/details/`
      )
    );
  });

  it('can edit an existing rule', async () => {
    const rule = UptimeRuleFixture({
      name: 'Existing Rule',
      projectSlug: project.slug,
      url: 'https://existing-url.com',
      owner: ActorFixture(),
      traceSampling: false,
      downtimeThreshold: 4,
      recoveryThreshold: 2,
    });
    render(<UptimeAlertForm rule={rule} handleDelete={jest.fn()} />, {organization});
    await screen.findByText('Configure Request');

    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Interval'}),
      'Every 10 minutes'
    );
    await selectEvent.select(screen.getByRole('combobox', {name: 'Environment'}), 'dev');

    fireEvent.change(screen.getByRole('slider', {name: 'Timeout'}), {
      target: {value: '7.5'},
    });

    await userEvent.clear(input('URL'));
    await userEvent.type(input('URL'), 'http://another-url.com');

    await selectEvent.select(screen.getByRole('combobox', {name: 'Method'}), 'POST');

    await userEvent.type(input('Body'), '{{"different": "value"}');

    await userEvent.type(input('Name of header 1'), 'X-Something');
    await userEvent.type(input('Value of X-Something'), 'Header Value');
    await userEvent.click(screen.getByRole('button', {name: 'Add Header'}));
    await userEvent.type(input('Name of header 2'), 'X-Another');
    await userEvent.type(input('Value of X-Another'), 'Second Value');

    await userEvent.click(screen.getByRole('checkbox', {name: 'Allow Sampling'}));

    await userEvent.clear(numberInput('Failure Tolerance'));
    await userEvent.type(numberInput('Failure Tolerance'), '6');
    await userEvent.clear(numberInput('Recovery Tolerance'));
    await userEvent.type(numberInput('Recovery Tolerance'), '3');

    await userEvent.clear(input('Uptime rule name'));
    await userEvent.type(input('Uptime rule name'), 'Updated name');

    await selectEvent.select(screen.getByRole('combobox', {name: 'Owner'}), 'Foo Bar');

    const updateMock = MockApiClient.addMockResponse({
      url: ruleEndpoint(rule.id),
      method: 'PUT',
      body: rule,
    });

    await userEvent.click(screen.getByRole('button', {name: 'Save Rule'}));

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        ruleEndpoint(rule.id),
        expect.objectContaining({
          data: expect.objectContaining({
            name: 'Updated name',
            environment: 'dev',
            owner: 'user:1',
            url: 'http://another-url.com',
            method: 'POST',
            headers: [
              ['X-Something', 'Header Value'],
              ['X-Another', 'Second Value'],
            ],
            body: '{"different": "value"}',
            intervalSeconds: 60 * 10,
            traceSampling: true,
            timeoutMs: 7500,
            downtimeThreshold: 6,
            recoveryThreshold: 3,
          }),
        })
      )
    );
  }, 20_000);

  it('hides the body for methods without one and sends no body', async () => {
    const rule = UptimeRuleFixture({
      projectSlug: project.slug,
      method: 'POST',
      body: '{"key": "value"}',
    });
    render(<UptimeAlertForm rule={rule} handleDelete={jest.fn()} />, {organization});
    await screen.findByText('Configure Request');

    expect(input('Body')).toBeInTheDocument();

    await selectEvent.select(screen.getByRole('combobox', {name: 'Method'}), 'HEAD');
    expect(screen.queryByRole('textbox', {name: 'Body'})).not.toBeInTheDocument();

    await selectEvent.select(screen.getByRole('combobox', {name: 'Method'}), 'GET');
    expect(screen.queryByRole('textbox', {name: 'Body'})).not.toBeInTheDocument();

    const updateMock = MockApiClient.addMockResponse({
      url: ruleEndpoint(rule.id),
      method: 'PUT',
      body: rule,
    });
    await userEvent.click(screen.getByRole('button', {name: 'Save Rule'}));

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        ruleEndpoint(rule.id),
        expect.objectContaining({
          data: expect.objectContaining({method: 'GET', body: null}),
        })
      )
    );
  });

  it('can create a new environment', async () => {
    const rule = UptimeRuleFixture({projectSlug: project.slug});
    render(<UptimeAlertForm rule={rule} handleDelete={jest.fn()} />, {organization});
    await screen.findByText('Configure Request');

    await userEvent.type(
      screen.getByRole('combobox', {name: 'Environment'}),
      'my-custom-env'
    );
    await userEvent.click(screen.getByRole('option', {name: 'Create "my-custom-env"'}));

    const updateMock = MockApiClient.addMockResponse({
      url: ruleEndpoint(rule.id),
      method: 'PUT',
      body: rule,
    });
    await userEvent.click(screen.getByRole('button', {name: 'Save Rule'}));

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        ruleEndpoint(rule.id),
        expect.objectContaining({
          data: expect.objectContaining({environment: 'my-custom-env'}),
        })
      )
    );
  });

  it('shows validation errors instead of saving an incomplete rule', async () => {
    const rule = UptimeRuleFixture({projectSlug: project.slug});
    render(<UptimeAlertForm rule={rule} handleDelete={jest.fn()} />, {organization});
    await screen.findByText('Configure Request');

    const updateMock = MockApiClient.addMockResponse({
      url: ruleEndpoint(rule.id),
      method: 'PUT',
    });

    await userEvent.clear(input('URL'));
    await userEvent.clear(input('Uptime rule name'));
    await userEvent.click(screen.getByRole('button', {name: 'Save Rule'}));

    await waitFor(() => expect(input('URL')).toBeInvalid());
    expect(input('Uptime rule name')).toBeInvalid();
    expect(updateMock).not.toHaveBeenCalled();
  });

  it('shows field errors returned by the API', async () => {
    const rule = UptimeRuleFixture({projectSlug: project.slug});
    render(<UptimeAlertForm rule={rule} handleDelete={jest.fn()} />, {organization});
    await screen.findByText('Configure Request');

    MockApiClient.addMockResponse({
      url: ruleEndpoint(rule.id),
      method: 'PUT',
      statusCode: 400,
      body: {url: ['Enter a valid URL.']},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Save Rule'}));

    await waitFor(() => expect(input('URL')).toBeInvalid());
  });

  it('renders and submits the assertion of an existing rule', async () => {
    const assertion: UptimeAssertion = {
      root: {
        op: UptimeOpType.AND,
        children: [
          {
            id: 'test-1',
            op: UptimeOpType.STATUS_CODE_CHECK,
            operator: {cmp: UptimeComparisonType.EQUALS},
            value: 200,
          },
        ],
        id: 'root-1',
      },
    };

    const rule = UptimeRuleFixture({
      name: 'Rule with Assertion',
      projectSlug: project.slug,
      url: 'https://existing-url.com',
      owner: ActorFixture(),
      assertion,
    });

    render(<UptimeAlertForm rule={rule} handleDelete={jest.fn()} />, {organization});
    await screen.findByText('Verification');

    const updateMock = MockApiClient.addMockResponse({
      url: ruleEndpoint(rule.id),
      method: 'PUT',
      body: rule,
    });

    await userEvent.click(screen.getByRole('button', {name: 'Save Rule'}));

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        ruleEndpoint(rule.id),
        expect.objectContaining({data: expect.objectContaining({assertion})})
      )
    );
  });

  it('preserves null assertion when editing rule without assertions', async () => {
    const rule = UptimeRuleFixture({
      name: 'Rule without Assertion',
      projectSlug: project.slug,
      url: 'https://existing-url.com',
      owner: ActorFixture(),
      assertion: null,
    });

    render(<UptimeAlertForm rule={rule} handleDelete={jest.fn()} />, {organization});
    await screen.findByText('Verification');

    expect(screen.getByRole('button', {name: 'Add Assertion'})).toBeInTheDocument();
    expect(screen.queryByPlaceholderText('code')).not.toBeInTheDocument();

    const updateMock = MockApiClient.addMockResponse({
      url: ruleEndpoint(rule.id),
      method: 'PUT',
      body: rule,
    });

    await userEvent.click(screen.getByRole('button', {name: 'Save Rule'}));

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        ruleEndpoint(rule.id),
        expect.objectContaining({data: expect.objectContaining({assertion: null})})
      )
    );
  });

  it('displays assertion compilation errors', async () => {
    const toastError = jest.spyOn(toast, 'error');
    const rule = UptimeRuleFixture({
      projectSlug: project.slug,
      assertion: {
        root: {
          op: UptimeOpType.AND,
          id: 'root-1',
          children: [
            {
              id: 'test-1',
              op: UptimeOpType.STATUS_CODE_CHECK,
              operator: {cmp: UptimeComparisonType.EQUALS},
              value: 200,
            },
          ],
        },
      },
    });

    render(<UptimeAlertForm rule={rule} handleDelete={jest.fn()} />, {organization});
    await screen.findByText('Verification');

    MockApiClient.addMockResponse({
      url: ruleEndpoint(rule.id),
      method: 'PUT',
      statusCode: 400,
      body: {
        assertion: {
          error: 'compilation_error',
          compileError: {
            type: 'invalid_json_path',
            msg: 'Invalid JSON path expression: syntax error at position 5',
            assertPath: ['0', '0'],
          },
        },
      },
    });

    await userEvent.click(screen.getByRole('button', {name: 'Save Rule'}));

    expect(
      await screen.findByText(
        'Invalid JSON Path: Invalid JSON path expression: syntax error at position 5'
      )
    ).toBeInTheDocument();
    expect(toastError).toHaveBeenCalledWith(
      'Failed to create monitor (Assertion Compilation Error)'
    );
  });

  it('displays assertion serialization error toast', async () => {
    const toastError = jest.spyOn(toast, 'error');
    const rule = UptimeRuleFixture({projectSlug: project.slug});

    render(<UptimeAlertForm rule={rule} handleDelete={jest.fn()} />, {organization});
    await screen.findByText('Verification');

    MockApiClient.addMockResponse({
      url: ruleEndpoint(rule.id),
      method: 'PUT',
      statusCode: 400,
      body: {
        assertion: {
          error: 'serialization_error',
          details: 'unknown variant `invalid_op`, expected one of `and`, `or`',
        },
      },
    });

    await userEvent.click(screen.getByRole('button', {name: 'Save Rule'}));

    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith(
        'Failed to create monitor (Assertion Serialization Error)'
      )
    );
  });
});
