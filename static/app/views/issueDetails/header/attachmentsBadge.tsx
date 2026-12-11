import {Fragment} from 'react';
import styled from '@emotion/styled';
import {IconAttachment} from '@sentry/icons/attachment';
import {keepPreviousData} from '@tanstack/react-query';

import {LinkButton} from '@sentry/scraps/button';

import {t, tct, tn} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import {useLocation} from 'sentry/utils/useLocation';
import {Divider} from 'sentry/views/issueDetails/divider';
import {
  MAX_ATTACHMENT_HEADER_COUNT,
  useGroupEventAttachments,
} from 'sentry/views/issueDetails/groupEventAttachments/useGroupEventAttachments';
import {Tab, TabPaths} from 'sentry/views/issueDetails/types';
import {useGroupDetailsRoute} from 'sentry/views/issueDetails/useGroupDetailsRoute';

export function AttachmentsBadge({group}: {group: Group}) {
  const location = useLocation();
  const {baseUrl} = useGroupDetailsRoute();
  const attachments = useGroupEventAttachments({
    group,
    activeAttachmentsTab: 'all',
    options: {placeholderData: keepPreviousData, fetchAllAvailable: true},
  });

  if (!attachments.totalHits) {
    return null;
  }

  return (
    <Fragment>
      <Divider />
      <AttachmentButton
        type="button"
        variant="link"
        icon={<IconAttachment size="xs" />}
        to={{pathname: `${baseUrl}${TabPaths[Tab.ATTACHMENTS]}`, query: location.query}}
        replace
        aria-label={t("View this issue's attachments")}
      >
        {attachments.totalHits > MAX_ATTACHMENT_HEADER_COUNT
          ? tct('[count]+ Attachments', {count: MAX_ATTACHMENT_HEADER_COUNT})
          : tn('%s Attachment', '%s Attachments', attachments.totalHits)}
      </AttachmentButton>
    </Fragment>
  );
}

const AttachmentButton = styled(LinkButton)`
  color: ${p => p.theme.tokens.content.secondary};
  text-decoration: underline;
  text-decoration-style: dotted;
`;
