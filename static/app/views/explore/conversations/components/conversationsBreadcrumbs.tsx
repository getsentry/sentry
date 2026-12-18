import {extractSelectionParameters} from 'sentry/components/pageFilters/parse';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {isUUID} from 'sentry/utils/string/isUUID';
import {EXPLORE_AGENTS_SUB_PATH} from 'sentry/utils/url/conversationPathnames';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {CONVERSATIONS_SIDEBAR_LABEL} from 'sentry/views/explore/conversations/settings';
import {getConversationDisplayId} from 'sentry/views/explore/conversations/utils/conversationDisplayId';
import {getConversationDetailUrl} from 'sentry/views/explore/conversations/utils/urlParams';
import {TopBar} from 'sentry/views/navigation/topBar';

const COPY_ID_LABEL = t('Copy conversation ID');

interface ConversationsBreadcrumbsProps {
  conversationId: string;
  /**
   * Conversations above this one in its `gen_ai.conversation.tree`, from the root
   * down to its parent. Each one becomes a crumb.
   */
  ancestorIds?: string[];
  /** The conversation's project, where its ancestors are looked up. */
  projectId?: number;
}

export function ConversationsBreadcrumbs({
  conversationId,
  ancestorIds = [],
  projectId,
}: ConversationsBreadcrumbsProps) {
  const organization = useOrganization();
  const location = useLocation();
  const conversationsBaseUrl = normalizeUrl(
    `/organizations/${organization.slug}/explore/${EXPLORE_AGENTS_SUB_PATH}/`
  );

  // Carry project/environment filters back to the landing page, then force the
  // default 24h period. BreadcrumbList link items build their own query, so this
  // replaces the legacy `preservePageFilters` flag.
  const query = {
    ...extractSelectionParameters(location.query),
    statsPeriod: '24h',
    start: undefined,
    end: undefined,
    referrer: 'conversations-breadcrumb',
  };

  return (
    <TopBar.Slot
      name="breadcrumbs"
      title={{
        type: 'page-title',
        label: t('Conversation %s', getConversationDisplayId(conversationId)),
        // UUIDs are shown truncated, so the full value needs a tooltip to stay readable.
        labelTooltip: isUUID(conversationId) ? conversationId : undefined,
        trailingActions: {
          type: 'copy',
          text: conversationId,
          label: COPY_ID_LABEL,
          tooltip: COPY_ID_LABEL,
          onCopy: () =>
            trackAnalytics('conversations.detail.copy-conversation-id', {organization}),
        },
      }}
      items={[
        {
          type: 'link',
          label: CONVERSATIONS_SIDEBAR_LABEL,
          to: {pathname: conversationsBaseUrl, query},
        },
        // No time range: the detail view searches back far enough to find them.
        ...ancestorIds.map(ancestorId => ({
          type: 'link' as const,
          label: t('Conversation %s', getConversationDisplayId(ancestorId)),
          to: getConversationDetailUrl(organization.slug, {
            conversationId: ancestorId,
            projects: projectId === undefined ? undefined : [projectId],
            referrer: 'conversation-tree-ancestor',
          }),
        })),
      ]}
    />
  );
}
