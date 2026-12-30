import {IconDownload} from '@sentry/icons/download';

import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {t} from 'sentry/locale';
import type {UseConversationsOptions} from 'sentry/views/explore/conversations/hooks/useConversation';
import type {Conversation} from 'sentry/views/explore/conversations/hooks/useConversations';
import {useExportConversation} from 'sentry/views/explore/conversations/hooks/useExportConversation';

interface ExportTranscriptButtonProps {
  conversation: UseConversationsOptions;
  subConversations: Conversation[];
}

export function ExportTranscriptButton({
  conversation,
  subConversations,
}: ExportTranscriptButtonProps) {
  const {copyConversation, downloadConversation, isExporting} = useExportConversation(
    conversation,
    subConversations
  );

  return (
    <DropdownMenu
      size="xs"
      trigger={triggerProps => (
        <OverlayTrigger.Button
          showChevron={false}
          {...triggerProps}
          size="xs"
          icon={<IconDownload />}
          busy={isExporting}
          disabled={isExporting}
          tooltipProps={
            isExporting
              ? {title: t('Loading the full conversation. This can take a while.')}
              : undefined
          }
        >
          {t('Export transcript')}
        </OverlayTrigger.Button>
      )}
      items={[
        {key: 'copy', label: t('Copy to clipboard'), onAction: copyConversation},
        {key: 'download', label: t('Download .md'), onAction: downloadConversation},
      ]}
    />
  );
}
