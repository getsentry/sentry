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
    channelName: z.string().trim(),
    channelId: z.string().trim(),
  })
  .nullable()
  .refine(
    value => !value || value.integrationId.length > 0,
    t('Choose a Slack workspace.')
  )
  .refine(
    value => !value?.integrationId || !!(value.channelName || value.channelId),
    t('Choose a Slack channel or enter a channel or user.')
  )
  .refine(
    value =>
      !value ||
      (value.channelName.length <= MAX_RECIPIENT_LENGTH &&
        value.channelId.length <= MAX_RECIPIENT_LENGTH),
    t('Enter a Slack name or ID with at most %s characters.', MAX_RECIPIENT_LENGTH)
  );

export type SlackChannelDraft = z.infer<typeof slackChannelSchema>;

export function getSlackChannelDraft(
  saved: SeerWorkflowSlackChannel | null | undefined
): SlackChannelDraft {
  return saved ? {...saved} : null;
}

export function getSlackChannelChange(
  draft: SlackChannelDraft,
  initial: SlackChannelDraft
): SeerWorkflowConfigUpdateRequest['slackChannel'] {
  if (!draft) {
    return initial ? null : undefined;
  }

  const {integrationId} = draft;
  const channelName = draft.channelName.trim();
  const channelId = draft.channelId.trim();
  if (
    integrationId === initial?.integrationId &&
    channelName === initial.channelName.trim() &&
    channelId === initial.channelId.trim()
  ) {
    return undefined;
  }

  return channelId
    ? {integrationId, channelId, ...(channelName ? {channelName} : {})}
    : {integrationId, channelName};
}
