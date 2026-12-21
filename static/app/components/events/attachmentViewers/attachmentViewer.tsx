import {Flex} from '@sentry/scraps/layout';

import {PanelItem} from 'sentry/components/panels/panelItem';
import type {IssueAttachment} from 'sentry/types/group';

import {ImageViewer} from './imageViewer';
import {JsonViewer} from './jsonViewer';
import {LogFileViewer} from './logFileViewer';
import {
  imageMimeTypes,
  jsonMimeTypes,
  logFileMimeTypes,
  nonPreviewableExtensions,
  webmMimeTypes,
} from './previewAttachmentTypes';
import {RRWebJsonViewer} from './rrwebJsonViewer';
import {VideoViewer} from './videoViewer';

interface AttachmentViewerProps {
  attachment: IssueAttachment;
  eventId: string;
  orgSlug: string;
  projectSlug: string;
}

function getViewer(props: AttachmentViewerProps) {
  if (nonPreviewableExtensions.some(ext => props.attachment.name.endsWith(ext))) {
    return null;
  }

  if (imageMimeTypes.includes(props.attachment.mimetype)) {
    return <ImageViewer {...props} />;
  }
  if (webmMimeTypes.includes(props.attachment.mimetype)) {
    return <VideoViewer {...props} />;
  }
  if (logFileMimeTypes.includes(props.attachment.mimetype)) {
    return <LogFileViewer {...props} />;
  }
  if (jsonMimeTypes.includes(props.attachment.mimetype)) {
    if (
      props.attachment.name === 'rrweb.json' ||
      props.attachment.name.startsWith('rrweb-')
    ) {
      return <RRWebJsonViewer {...props} />;
    }
    return <JsonViewer {...props} />;
  }
  return null;
}

export function AttachmentViewer(props: AttachmentViewerProps) {
  const viewer = getViewer(props);

  if (!viewer) {
    return null;
  }

  return (
    <Flex column="auto / span 3" justify="center">
      {flexProps => <PanelItem {...flexProps}>{viewer}</PanelItem>}
    </Flex>
  );
}
