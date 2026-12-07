import {OrganizationFixture} from 'sentry-fixture/organization';
import {SeerChatModelsFixture} from 'sentry-fixture/seerChatModels';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {FieldGroup} from '@sentry/scraps/form';

import {OrganizationsStore} from 'sentry/stores/organizationsStore';
import {useChatModelSelection} from 'sentry/views/seerExplorer/chatModels';

import {DefaultChatModelField} from 'getsentry/views/seerAutomation/components/defaultChatModelField';

function ChatModelSelectionReader() {
  useChatModelSelection({
    runId: null,
    runIsChat: undefined,
    runSelection: undefined,
    runSelectionReplaced: undefined,
    isSending: false,
  });
  return null;
}

describe('DefaultChatModelField', () => {
  const organization = OrganizationFixture({
    features: ['token-billed-seer-enabled', 'seer-chat-model-selection'],
    access: ['org:write'],
    defaultSeerChatModelSelection: {model: 'opus-5.5', reasoning_effort: 'high'},
  });

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    OrganizationsStore.load([organization]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/chat-models/`,
      body: SeerChatModelsFixture(),
    });
  });

  it("shows the organization's default", async () => {
    render(
      <FieldGroup>
        <DefaultChatModelField organization={organization} />
      </FieldGroup>,
      {organization}
    );

    expect(
      await screen.findByRole('button', {name: /Default Chat Model/})
    ).toHaveTextContent('Opus 5.5 · High');
  });

  it('shows the default when chat no longer offers the stored model', async () => {
    const staleOrganization = OrganizationFixture({
      ...organization,
      defaultSeerChatModelSelection: {model: 'sonnet-4.6', reasoning_effort: 'medium'},
    });

    render(
      <FieldGroup>
        <DefaultChatModelField organization={staleOrganization} />
      </FieldGroup>,
      {organization: staleOrganization}
    );

    expect(
      await screen.findByRole('button', {name: /Default Chat Model/})
    ).toHaveTextContent('Sonnet 5.5 · Medium');
  });

  it('offers the models and efforts chat serves', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/chat-models/`,
      body: SeerChatModelsFixture({
        models: [
          {
            alias: 'opus-6',
            label: 'Opus 6',
            efforts: ['medium', 'high'],
            default_effort: 'high',
          },
        ],
        default_selection: {model: 'opus-6', reasoning_effort: 'high'},
      }),
    });

    render(
      <FieldGroup>
        <DefaultChatModelField organization={organization} />
      </FieldGroup>,
      {organization}
    );

    const button = await screen.findByRole('button', {name: /Default Chat Model/});
    expect(button).toHaveTextContent('Opus 6 · High');
    await userEvent.click(button);
    const opus = screen.getByRole('group', {name: 'Opus 6'});
    expect(
      within(opus)
        .getAllByRole('option')
        .map(option => option.textContent)
    ).toEqual(['Medium', 'High']);
    expect(screen.queryByRole('group', {name: 'Opus 5.5'})).not.toBeInTheDocument();
  });

  it('saves the picked model and effort', async () => {
    const putMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/`,
      method: 'PUT',
      body: {
        ...organization,
        defaultSeerChatModelSelection: {model: 'haiku-5.5', reasoning_effort: 'low'},
      },
    });

    render(
      <FieldGroup>
        <DefaultChatModelField organization={organization} />
      </FieldGroup>,
      {organization}
    );

    await userEvent.click(
      await screen.findByRole('button', {name: /Default Chat Model/})
    );
    const haiku = screen.getByRole('group', {name: 'Haiku 5.5'});
    await userEvent.click(within(haiku).getByRole('option', {name: 'Low'}));

    await waitFor(() => {
      expect(putMock).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/`,
        expect.objectContaining({
          method: 'PUT',
          data: {
            defaultSeerChatModelSelection: {model: 'haiku-5.5', reasoning_effort: 'low'},
          },
        })
      );
    });
  });

  it("refreshes the chat picker's organization default", async () => {
    const selectionMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/chat-model-selection/`,
      body: {
        last_model_selection: null,
        default_model_selection: {model: 'opus-5.5', reasoning_effort: 'high'},
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/`,
      method: 'PUT',
      body: organization,
    });

    render(
      <FieldGroup>
        <DefaultChatModelField organization={organization} />
        <ChatModelSelectionReader />
      </FieldGroup>,
      {organization}
    );
    await waitFor(() => expect(selectionMock).toHaveBeenCalledTimes(1));

    await userEvent.click(
      await screen.findByRole('button', {name: /Default Chat Model/})
    );
    const haiku = screen.getByRole('group', {name: 'Haiku 5.5'});
    await userEvent.click(within(haiku).getByRole('option', {name: 'Low'}));

    await waitFor(() => expect(selectionMock).toHaveBeenCalledTimes(2));
  });

  it('is read-only without org:write', async () => {
    const readOnlyOrganization = OrganizationFixture({
      ...organization,
      access: ['org:read'],
    });

    render(
      <FieldGroup>
        <DefaultChatModelField organization={readOnlyOrganization} />
      </FieldGroup>,
      {organization: readOnlyOrganization}
    );

    expect(
      await screen.findByRole('button', {name: /Default Chat Model/})
    ).toBeDisabled();
  });

  it('is hidden when chat offers no models', async () => {
    const chatModels = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/chat-models/`,
      body: {models: [], default_selection: null},
    });

    render(
      <FieldGroup>
        <DefaultChatModelField organization={organization} />
      </FieldGroup>,
      {organization}
    );

    await waitFor(() => expect(chatModels).toHaveBeenCalledTimes(1));
    expect(
      screen.queryByRole('button', {name: /Default Chat Model/})
    ).not.toBeInTheDocument();
  });

  it.each([
    ['without token billing', []],
    ['with token billing but without the rollout flag', ['token-billed-seer-enabled']],
  ])('is hidden %s', (_, features) => {
    const otherOrganization = OrganizationFixture({features, access: ['org:write']});
    const chatModels = MockApiClient.addMockResponse({
      url: `/organizations/${otherOrganization.slug}/seer/chat-models/`,
      body: SeerChatModelsFixture(),
    });

    render(
      <FieldGroup>
        <DefaultChatModelField organization={otherOrganization} />
      </FieldGroup>,
      {organization: otherOrganization}
    );

    expect(screen.queryByText('Default Chat Model')).not.toBeInTheDocument();
    expect(chatModels).not.toHaveBeenCalled();
  });
});
