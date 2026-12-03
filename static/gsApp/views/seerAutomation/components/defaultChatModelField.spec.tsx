import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {FieldGroup} from '@sentry/scraps/form';

import {DefaultChatModelField} from 'getsentry/views/seerAutomation/components/defaultChatModelField';

describe('DefaultChatModelField', () => {
  const organization = OrganizationFixture({
    features: ['token-billed-seer-enabled'],
    access: ['org:write'],
    defaultSeerChatModelSelection: {model: 'opus-5.5', reasoning_effort: 'high'},
  });

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it("shows the organization's default", () => {
    render(
      <FieldGroup>
        <DefaultChatModelField organization={organization} />
      </FieldGroup>,
      {organization}
    );

    expect(screen.getByRole('button', {name: /Default Chat Model/})).toHaveTextContent(
      'Opus 5.5 · High'
    );
  });

  it('shows the default when chat no longer offers the stored model', () => {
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

    expect(screen.getByRole('button', {name: /Default Chat Model/})).toHaveTextContent(
      'Sonnet 5.5 · Medium'
    );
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

    await userEvent.click(screen.getByRole('button', {name: /Default Chat Model/}));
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

  it('is hidden without token-billed Seer', () => {
    const otherOrganization = OrganizationFixture({access: ['org:write']});

    render(
      <FieldGroup>
        <DefaultChatModelField organization={otherOrganization} />
      </FieldGroup>,
      {organization: otherOrganization}
    );

    expect(screen.queryByText('Default Chat Model')).not.toBeInTheDocument();
  });
});
