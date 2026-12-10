import {IconChat} from '@sentry/icons/chat';

import {
  ResourceLink,
  type ResourceLinkFormatProps,
} from 'sentry/components/seer/markdown/embeds/components/resourceLink';
import type {EmbedOutput} from 'sentry/components/seer/markdown/embeds/utils';
import {t} from 'sentry/locale';
import {getConversationHref} from 'sentry/utils/url/conversationPathnames';
import {useOrganization} from 'sentry/utils/useOrganization';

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
