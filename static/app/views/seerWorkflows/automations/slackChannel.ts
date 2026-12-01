import {z} from 'zod';

import {t} from 'sentry/locale';
import type {
  SeerWorkflowConfigUpdateRequest,
  SeerWorkflowSlackChannel,
} from 'sentry/views/seerWorkflows/types';

const MAX_RECIPIENT_LENGTH = 255;

export const slackChannelSchema = z
  .object({
    integrationId: z.string(),
    method: z.enum(['channel', 'name', 'id']),
    recipient: z.string().trim(),
  })
  .nullable()
  .refine(
    value => !value || value.integrationId.length > 0,
    t('Choose a Slack workspace.')
  )
  .refine(
    value => !value?.integrationId || value.recipient.length > 0,
    t('Choose a Slack channel or enter a channel or user.')
  )
  .refine(
    value => !value || value.recipient.length <= MAX_RECIPIENT_LENGTH,
    t('Enter a Slack name or ID with at most %s characters.', MAX_RECIPIENT_LENGTH)
  );

export type SlackChannelDraft = z.infer<typeof slackChannelSchema>;

export function getSlackChannelDraft(
  saved: SeerWorkflowSlackChannel | null | undefined
): SlackChannelDraft {
  return saved
    ? {integrationId: saved.integrationId, method: 'id', recipient: saved.channelId}
    : null;
}

export function getSlackChannelChange(
  draft: SlackChannelDraft,
  initial: SlackChannelDraft
): Pick<SeerWorkflowConfigUpdateRequest, 'slackChannel'> {
  if (!draft) {
    return initial ? {slackChannel: null} : {};
  }

  const byName = draft.method === 'name';
  if (
    draft.integrationId === initial?.integrationId &&
    draft.recipient === initial.recipient &&
    byName === (initial.method === 'name')
  ) {
    return {};
  }

  return {
    slackChannel: {
      integrationId: draft.integrationId,
      ...(byName ? {channelName: draft.recipient} : {channelId: draft.recipient}),
    },
  };
}
