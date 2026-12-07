import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {z} from 'zod';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';

import type {SeerWorkflowSlackChannel} from 'sentry/views/seerWorkflows/types';

import {getSlackChannelDraft, slackChannelSchema} from './slackChannel';
import {SlackNotificationsField} from './slackNotificationsField';

function TestForm({
  onSubmit,
  readOnly = false,
  savedDestination = null,
}: {
  onSubmit?: jest.Mock;
  readOnly?: boolean;
  savedDestination?: SeerWorkflowSlackChannel | null;
}) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {slackChannel: getSlackChannelDraft(savedDestination)},
    validators: {onDynamic: z.object({slackChannel: slackChannelSchema})},
    onSubmit: ({value}) => onSubmit?.(value),
  });
  return (
    <form.AppForm form={form}>
      <SlackNotificationsField
        fields={{slackChannel: 'slackChannel'}}
        form={form}
        hintText="Announce each run in Slack."
        readOnly={readOnly}
        savedDestination={savedDestination}
      />
      <form.SubmitButton>Save</form.SubmitButton>
    </form.AppForm>
  );
}

describe('SlackNotificationsField', () => {
  const organization = OrganizationFixture();
  const integrationsUrl = `/organizations/${organization.slug}/integrations/`;

  it('names the saved workspace when multiple workspaces are connected', async () => {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: [
        OrganizationIntegrationsFixture({id: '1', name: 'Engineering'}),
        OrganizationIntegrationsFixture({id: '2', name: 'Support'}),
      ],
    });

    render(
      <TestForm
        readOnly
        savedDestination={{
          integrationId: '2',
          channelId: 'C123',
          channelName: '#deploys',
        }}
      />,
      {organization}
    );

    expect(await screen.findByText('Support')).toBeInTheDocument();
    expect(screen.getByText('#deploys')).toBeInTheDocument();
  });

  it('clears the previous recipient on workspace switch and accepts an ID', async () => {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: [
        OrganizationIntegrationsFixture({id: '1', name: 'Engineering'}),
        OrganizationIntegrationsFixture({id: '2', name: 'Support'}),
      ],
    });
    MockApiClient.addMockResponse({
      url: `${integrationsUrl}1/channels/`,
      body: {results: []},
    });
    MockApiClient.addMockResponse({
      url: `${integrationsUrl}2/channels/`,
      statusCode: 503,
    });
    const onSubmit = jest.fn();

    render(<TestForm onSubmit={onSubmit} />, {organization});

    const workspace = await screen.findByLabelText('Slack workspace');
    expect(screen.getByLabelText('Slack channel or user name')).toBeDisabled();
    await selectEvent.select(workspace, 'Engineering');
    await userEvent.type(screen.getByLabelText('Slack channel or user name'), '#deploys');
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Slack channel or user ID'}),
      'C123'
    );
    await selectEvent.select(workspace, 'Support');
    expect(screen.getByLabelText('Slack channel or user name')).toHaveValue('');

    expect(
      await screen.findByText('Could not load channels. Enter a name or ID to continue.')
    ).toBeInTheDocument();
    const recipient = screen.getByRole('textbox', {name: 'Slack channel or user ID'});
    expect(recipient).toHaveValue('');
    await userEvent.type(recipient, 'U456');
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith({
        slackChannel: {integrationId: '2', channelName: '', channelId: 'U456'},
      })
    );
  });

  it('keeps a typed name distinct from picking a channel with that name', async () => {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: [OrganizationIntegrationsFixture({id: '1', name: 'Engineering'})],
    });
    MockApiClient.addMockResponse({
      url: `${integrationsUrl}1/channels/`,
      body: {results: [{id: 'C123', display: '#deploys'}]},
    });
    const onSubmit = jest.fn();
    render(<TestForm onSubmit={onSubmit} />, {organization});

    const browse = await screen.findByRole('button', {name: 'Browse channels'});
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Slack channel or user name'}),
      '#deploys'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));
    expect(onSubmit).toHaveBeenLastCalledWith({
      slackChannel: {integrationId: '1', channelName: '#deploys', channelId: ''},
    });

    await userEvent.click(browse);
    await userEvent.click(await screen.findByRole('option', {name: '#deploys'}));
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));
    expect(onSubmit).toHaveBeenLastCalledWith({
      slackChannel: {integrationId: '1', channelName: '', channelId: 'C123'},
    });
  });

  it('lets editors enter and clear a name and ID independently', async () => {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: [OrganizationIntegrationsFixture({id: '1', name: 'Engineering'})],
    });
    MockApiClient.addMockResponse({
      url: `${integrationsUrl}1/channels/`,
      body: {results: []},
    });
    const onSubmit = jest.fn();
    render(<TestForm onSubmit={onSubmit} />, {organization});

    const name = await screen.findByRole('textbox', {name: 'Slack channel or user name'});
    const id = screen.getByRole('textbox', {name: 'Slack channel or user ID'});
    await userEvent.type(name, '@Riley');
    await userEvent.type(id, 'U123');
    expect(name).toHaveValue('@Riley');
    await userEvent.clear(name);
    await userEvent.type(name, 'Riley Example');
    expect(id).toHaveValue('U123');

    await userEvent.click(screen.getByRole('button', {name: 'Save'}));
    expect(onSubmit).toHaveBeenCalledWith({
      slackChannel: {integrationId: '1', channelName: 'Riley Example', channelId: 'U123'},
    });
  });

  it('shows the saved label and ID when a live suggestion has a different label', async () => {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: [OrganizationIntegrationsFixture({id: '1', name: 'Engineering'})],
    });
    MockApiClient.addMockResponse({
      url: `${integrationsUrl}1/channels/`,
      body: {results: [{id: 'C123', display: '#release-updates'}]},
    });
    render(
      <TestForm
        savedDestination={{integrationId: '1', channelId: 'C123', channelName: 'deploys'}}
      />,
      {organization}
    );

    await screen.findByRole('button', {name: 'Browse channels'});
    expect(screen.getByRole('textbox', {name: 'Slack channel or user name'})).toHaveValue(
      'deploys'
    );
    expect(screen.getByRole('textbox', {name: 'Slack channel or user ID'})).toHaveValue(
      'C123'
    );
  });

  it('shows the saved label in edit mode when its workspace is unavailable', async () => {
    MockApiClient.addMockResponse({url: integrationsUrl, body: []});
    render(
      <TestForm
        savedDestination={{integrationId: '1', channelId: 'U123', channelName: '@Riley'}}
      />,
      {organization}
    );

    expect(await screen.findByText('Workspace unavailable')).toBeInTheDocument();
    expect(screen.getByText('@Riley')).toBeInTheDocument();
  });

  it('can remove a saved recipient absent from channel suggestions', async () => {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: [OrganizationIntegrationsFixture({id: '1', name: 'Engineering'})],
    });
    MockApiClient.addMockResponse({
      url: `${integrationsUrl}1/channels/`,
      body: {results: []},
    });
    const onSubmit = jest.fn();
    render(
      <TestForm
        onSubmit={onSubmit}
        savedDestination={{integrationId: '1', channelId: 'U123', channelName: 'riley'}}
      />,
      {organization}
    );

    const destination = await screen.findByLabelText('Slack channel or user name');
    expect(destination).toHaveValue('riley');
    await userEvent.click(screen.getByRole('button', {name: 'Remove destination'}));
    expect(destination).toHaveValue('');
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({slackChannel: null}));
  });
});
