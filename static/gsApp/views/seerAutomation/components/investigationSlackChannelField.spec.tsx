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

    render(
      <InvestigationSlackChannelField
        channelField="seerInvestigationSlackChannelId"
        label="Alerts Channel"
        hintText="Where alerts go."
      />,
      {organization}
    );

    await userEvent.type(screen.getByRole('textbox', {name: 'Alerts Channel'}), 'C123');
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

    render(
      <InvestigationSlackChannelField
        channelField="seerInvestigationSlackChannelId"
        label="Alerts Channel"
        hintText="Where alerts go."
      />,
      {organization: {...organization, seerInvestigationSlackChannelId: 'C456'}}
    );

    expect(screen.getByDisplayValue('C456')).toBeInTheDocument();
    await userEvent.clear(screen.getByRole('textbox', {name: 'Alerts Channel'}));
    await userEvent.tab();

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({data: {seerInvestigationSlackChannelId: null}})
      )
    );
  });

  it('saves the breached metrics channel to its own field', async () => {
    const save = mockSave();

    render(
      <InvestigationSlackChannelField
        channelField="seerBreachedMetricsSlackChannelId"
        label="Breached Metric Alerts Channel"
        hintText="Where breached metric alerts go."
      />,
      {organization: {...organization, seerInvestigationSlackChannelId: 'C456'}}
    );

    const input = screen.getByRole('textbox', {name: 'Breached Metric Alerts Channel'});
    expect(input).toHaveValue('');
    await userEvent.type(input, 'C789');
    await userEvent.tab();

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({data: {seerBreachedMetricsSlackChannelId: 'C789'}})
      )
    );
  });

  it('cannot be changed without permission to edit organization settings', () => {
    render(
      <InvestigationSlackChannelField
        channelField="seerInvestigationSlackChannelId"
        label="Alerts Channel"
        hintText="Where alerts go."
      />,
      {organization: {...organization, access: ['org:read']}}
    );

    expect(screen.getByRole('textbox', {name: 'Alerts Channel'})).toBeDisabled();
  });
});
