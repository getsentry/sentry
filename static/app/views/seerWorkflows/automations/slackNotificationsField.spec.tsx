import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {z} from 'zod';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';

import {getSlackChannelDraft, slackChannelSchema} from './slackChannel';
import {SlackNotificationsField} from './slackNotificationsField';

function TestForm({onSubmit}: {onSubmit: jest.Mock}) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {slackChannel: getSlackChannelDraft(null)},
    validators: {onDynamic: z.object({slackChannel: slackChannelSchema})},
    onSubmit: ({value}) => onSubmit(value),
  });
  return (
    <form.AppForm form={form}>
      <SlackNotificationsField
        fields={{slackChannel: 'slackChannel'}}
        form={form}
        hintText="Announce each run in Slack."
        readOnly={false}
        savedDestination={null}
      />
      <form.SubmitButton>Save</form.SubmitButton>
    </form.AppForm>
  );
}

describe('SlackNotificationsField', () => {
  const organization = OrganizationFixture();
  const integrationsUrl = `/organizations/${organization.slug}/integrations/`;

  it('discards the recipient on workspace change and allows manual ID entry after channel loading fails', async () => {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: [
        OrganizationIntegrationsFixture({id: '1', name: 'Engineering'}),
        OrganizationIntegrationsFixture({id: '2', name: 'Support'}),
      ],
    });
    MockApiClient.addMockResponse({
      url: `${integrationsUrl}1/channels/`,
      body: {results: [{id: 'C123', display: '#deploys'}]},
    });
    MockApiClient.addMockResponse({
      url: `${integrationsUrl}2/channels/`,
      statusCode: 503,
    });
    const onSubmit = jest.fn();

    render(<TestForm onSubmit={onSubmit} />, {organization});

    await userEvent.click(
      await screen.findByRole('button', {name: 'Add Slack destination'})
    );
    const workspace = screen.getByLabelText('Slack workspace');
    await selectEvent.select(workspace, 'Engineering');
    await selectEvent.select(screen.getByLabelText('Slack channel'), '#deploys');
    await selectEvent.select(workspace, 'Support');
    expect(
      await screen.findByText('Could not load channels. Enter a name or ID to continue.')
    ).toBeInTheDocument();
    expect(screen.queryByText('#deploys')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));
    await waitFor(() =>
      expect(screen.getByLabelText('Slack channel')).toHaveAccessibleDescription(
        'Choose a Slack channel or enter a channel or user.'
      )
    );
    expect(onSubmit).not.toHaveBeenCalled();

    await selectEvent.select(screen.getByLabelText('Find a destination'), 'Enter an ID');
    const recipient = screen.getByRole('textbox', {name: 'Slack channel or user ID'});
    expect(recipient).toHaveValue('');
    await userEvent.type(recipient, 'U456');
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith({
        slackChannel: {integrationId: '2', method: 'id', recipient: 'U456'},
      })
    );
  });
});
