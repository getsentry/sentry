import {IconChat} from '@sentry/icons/chat';

import {t} from 'sentry/locale';
import {getConversationHref} from 'sentry/utils/url/conversationPathnames';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  ResourceLink,
  type ResourceLinkFormatProps,
} from 'sentry/views/seer/markdown/embeds/components/resourceLink';
import type {EmbedOutput} from 'sentry/views/seer/markdown/embeds/utils';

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
      href={getConversationHref(data, organization.slug)}
      title={data.title ?? t('Conversation %s', data.id)}
    />
  );
}
