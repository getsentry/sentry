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
    const onSubmit = jest.fn();

    render(<TestForm onSubmit={onSubmit} />, {organization});

    const workspace = await screen.findByLabelText('Slack workspace');
    expect(screen.getByLabelText('Slack channel or user name')).toBeDisabled();
    await selectEvent.select(workspace, 'Engineering');
    await userEvent.click(screen.getByRole('button', {name: 'Use a Slack ID'}));
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Slack channel or user ID'}),
      'C123'
    );
    await selectEvent.select(workspace, 'Support');
    expect(screen.getByLabelText('Slack channel or user name')).toHaveValue('');

    await userEvent.click(screen.getByRole('button', {name: 'Use a Slack ID'}));
    const recipient = screen.getByRole('textbox', {name: 'Slack channel or user ID'});
    expect(recipient).toHaveValue('');
    await userEvent.type(recipient, 'U456');
    await userEvent.keyboard('{Enter}');
    expect(onSubmit).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith({
        slackChannel: {integrationId: '2', channelName: '', channelId: 'U456'},
      })
    );
  });

  it('keeps the channel name unsaved on Enter until Save is clicked', async () => {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: [OrganizationIntegrationsFixture({id: '1', name: 'Engineering'})],
    });
    const onSubmit = jest.fn();
    render(<TestForm onSubmit={onSubmit} />, {organization});

    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Slack channel or user name'}),
      '#deploys'
    );
    await userEvent.keyboard('{Enter}');
    expect(onSubmit).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', {name: 'Save'}));
    expect(onSubmit).toHaveBeenCalledWith({
      slackChannel: {integrationId: '1', channelName: '#deploys', channelId: ''},
    });
  });

  it('requires a visible recipient after switching away from an edited name', async () => {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: [OrganizationIntegrationsFixture({id: '1', name: 'Engineering'})],
    });
    const onSubmit = jest.fn();
    render(
      <TestForm
        onSubmit={onSubmit}
        savedDestination={{integrationId: '1', channelId: 'U123', channelName: '@Riley'}}
      />,
      {organization}
    );

    const name = await screen.findByRole('textbox', {name: 'Slack channel or user name'});
    await userEvent.clear(name);
    await userEvent.type(name, 'Riley Example');
    await userEvent.click(screen.getByRole('button', {name: 'Use a Slack ID'}));

    const id = screen.getByRole('textbox', {name: 'Slack channel or user ID'});
    expect(id).toHaveValue('');
    expect(id).toHaveFocus();
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(id).toHaveAccessibleDescription(
      'Enter a name or ID for the Slack channel or user.'
    );
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('shows the saved name and ID in their respective modes', async () => {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: [OrganizationIntegrationsFixture({id: '1', name: 'Engineering'})],
    });
    render(
      <TestForm
        savedDestination={{integrationId: '1', channelId: 'C123', channelName: 'deploys'}}
      />,
      {organization}
    );

    const nameInput = await screen.findByRole('textbox', {
      name: 'Slack channel or user name',
    });
    expect(nameInput).toHaveValue('deploys');
    expect(nameInput).toHaveAttribute('data-1p-ignore');
    await userEvent.click(screen.getByRole('button', {name: 'Use a Slack ID'}));
    const idInput = screen.getByRole('textbox', {name: 'Slack channel or user ID'});
    expect(idInput).toHaveValue('C123');
    expect(idInput).toHaveAttribute('data-1p-ignore');
    await userEvent.click(screen.getByRole('button', {name: 'Use a Slack name'}));
    expect(screen.getByRole('textbox', {name: 'Slack channel or user name'})).toHaveValue(
      'deploys'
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

  it('can remove a saved recipient', async () => {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: [OrganizationIntegrationsFixture({id: '1', name: 'Engineering'})],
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
