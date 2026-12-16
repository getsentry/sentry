import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {InvestigationSlackChannelField} from 'getsentry/views/seerAutomation/components/investigationSlackChannelField';

describe('InvestigationSlackChannelField', () => {
  const organization = OrganizationFixture({
    features: ['investigations-first-class-slack'],
    access: ['org:write'],
  });

  function mockSave() {
    return MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/`,
      method: 'PUT',
      body: organization,
    });
  }

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('saves the channel ID as it was typed', async () => {
    const save = mockSave();

    render(<InvestigationSlackChannelField />, {organization});

    await userEvent.type(screen.getByRole('textbox', {name: 'Slack channel ID'}), 'C123');
    await userEvent.tab();

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({data: {seerInvestigationSlackChannelId: 'C123'}})
      )
    );
  });

  it('shows the saved channel ID and clears it when emptied', async () => {
    const save = mockSave();

    render(<InvestigationSlackChannelField />, {
      organization: {...organization, seerInvestigationSlackChannelId: 'C456'},
    });

    expect(screen.getByDisplayValue('C456')).toBeInTheDocument();
    await userEvent.clear(screen.getByRole('textbox', {name: 'Slack channel ID'}));
    await userEvent.tab();

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({data: {seerInvestigationSlackChannelId: null}})
      )
    );
  });

  it('cannot be changed without permission to edit organization settings', () => {
    render(<InvestigationSlackChannelField />, {
      organization: {...organization, access: ['org:read']},
    });

    expect(screen.getByRole('textbox', {name: 'Slack channel ID'})).toBeDisabled();
  });
});
