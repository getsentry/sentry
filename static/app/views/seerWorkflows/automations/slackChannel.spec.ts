import {
  getSlackChannelChange,
  getSlackChannelDraft,
  slackChannelSchema,
} from './slackChannel';

describe('getSlackChannelChange', () => {
  const saved = getSlackChannelDraft({
    integrationId: '1',
    channelId: 'C123',
    channelName: 'deploys',
  });

  it('omits an unset or unchanged destination', () => {
    expect(getSlackChannelChange(null, null)).toEqual({});
    expect(getSlackChannelChange(saved, saved)).toEqual({});
    expect(
      getSlackChannelChange(
        {integrationId: '1', method: 'channel', recipient: 'C123'},
        saved
      )
    ).toEqual({});
  });

  it('clears a saved destination explicitly', () => {
    expect(getSlackChannelChange(null, saved)).toEqual({slackChannel: null});
  });

  it('uses the entered name or stable ID for a replacement', () => {
    const named = slackChannelSchema.parse({
      integrationId: '1',
      method: 'name',
      recipient: ' @riley ',
    });
    expect(getSlackChannelChange(named, saved)).toEqual({
      slackChannel: {integrationId: '1', channelName: '@riley'},
    });
    expect(
      getSlackChannelChange({integrationId: '2', method: 'id', recipient: 'U456'}, saved)
    ).toEqual({slackChannel: {integrationId: '2', channelId: 'U456'}});
  });

  it('rejects incomplete destinations', () => {
    expect(
      slackChannelSchema.safeParse({integrationId: '', method: 'id', recipient: 'C1'})
        .success
    ).toBe(false);
    expect(
      slackChannelSchema.safeParse({integrationId: '1', method: 'name', recipient: ' '})
        .success
    ).toBe(false);
  });
});
