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
    await selectEvent.select(workspace, 'Support');
    expect(screen.getByLabelText('Slack channel or user name')).toHaveValue('');

    expect(
      await screen.findByText('Could not load channels. Enter a name or ID to continue.')
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Use a Slack ID'}));
    const recipient = screen.getByRole('textbox', {name: 'Slack channel or user ID'});
    expect(recipient).toHaveValue('');
    expect(recipient).toHaveFocus();
    await userEvent.type(recipient, 'U456');
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith({
        slackChannel: {integrationId: '2', method: 'id', recipient: 'U456'},
      })
    );
  });

  it('requires an ID after switching away from a typed Slack name', async () => {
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
        savedDestination={{
          integrationId: '1',
          channelId: 'C123',
          channelName: '#deploys',
        }}
      />,
      {organization}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Use a Slack ID'}));
    expect(screen.getByRole('textbox', {name: 'Slack channel or user ID'})).toHaveValue(
      'C123'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Search by name'}));
    const name = screen.getByRole('textbox', {name: 'Slack channel or user name'});
    await userEvent.clear(name);
    await userEvent.type(name, '#support');
    await userEvent.click(screen.getByRole('button', {name: 'Use a Slack ID'}));
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(
      screen.getByRole('textbox', {name: 'Slack channel or user ID'})
    ).toHaveAccessibleDescription('Choose a Slack channel or enter a channel or user.');
    expect(onSubmit).not.toHaveBeenCalled();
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
