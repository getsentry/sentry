import {IconChat} from '@sentry/icons/chat';

import {
  ResourceLink,
  type ResourceLinkFormatProps,
} from 'sentry/components/seer/markdown/embeds/components/resourceLink';
import type {EmbedOutput} from 'sentry/components/seer/markdown/embeds/utils';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getConversationDetailUrl} from 'sentry/views/explore/conversations/utils/urlParams';

export type ConversationData = EmbedOutput<'conversation'>;

interface ConversationLinkProps extends ResourceLinkFormatProps {
  data: ConversationData;
}

export function ConversationLink({data, format}: ConversationLinkProps) {
  const organization = useOrganization();

  return (
    <ResourceLink
      format={format}
      icon={IconChat}
      href={getConversationDetailUrl(organization.slug, {
        conversationId: data.id,
        start: data.start,
        end: data.end,
        projects: data.projects,
        referrer: 'seer-conversation-embed',
      })}
      title={data.title ?? t('Conversation %s', data.id)}
    />
  );
}
