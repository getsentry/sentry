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

  it('omits a destination when the edited values equal the saved values', () => {
    expect(
      getSlackChannelChange(
        {integrationId: '1', channelId: 'C123', channelName: ' deploys '},
        saved
      )
    ).toBeUndefined();
  });

  it.each([
    {channelName: '@Riley'},
    {channelId: 'U123'},
    {channelName: '@Riley', channelId: 'U123'},
  ])('submits the supplied destination values %j', expected => {
    expect(
      getSlackChannelChange(
        {
          integrationId: '1',
          channelName: expected.channelName ?? '',
          channelId: expected.channelId ?? '',
        },
        saved
      )
    ).toEqual({integrationId: '1', ...expected});
  });

  it('sends null only when removing a saved destination', () => {
    expect(getSlackChannelChange(null, saved)).toBeNull();
    expect(getSlackChannelChange(null, null)).toBeUndefined();
  });

  it('rejects incomplete destinations', () => {
    expect(
      slackChannelSchema.safeParse({integrationId: '', channelId: 'C1', channelName: ''})
        .success
    ).toBe(false);
    expect(
      slackChannelSchema.safeParse({integrationId: '1', channelId: '', channelName: ' '})
        .success
    ).toBe(false);
  });
});
