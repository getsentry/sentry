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

  it('returns no change when the same Slack ID is entered again', () => {
    expect(
      getSlackChannelChange({integrationId: '1', method: 'id', recipient: 'C123'}, saved)
    ).toBeUndefined();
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
