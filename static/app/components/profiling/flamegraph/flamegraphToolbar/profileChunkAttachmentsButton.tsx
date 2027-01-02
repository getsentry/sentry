import {IconDownload} from '@sentry/icons/download';
import {IconOpen} from '@sentry/icons/open';
import * as Sentry from '@sentry/react';
import {skipToken, useQuery} from '@tanstack/react-query';
import {parseAsString, useQueryStates} from 'nuqs';

import {DropdownMenu, type MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {toast} from '@sentry/scraps/toast';

import {hasEveryAccess} from 'sentry/components/acl/access';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {resolveHostname} from 'sentry/utils/api/resolveHostname';
import {getShortEventId} from 'sentry/utils/events';
import {useCurrentProjectFromRouteParam} from 'sentry/utils/profiling/hooks/useCurrentProjectFromRouteParam';
import {openInPerfetto} from 'sentry/utils/profiling/openInPerfetto';
import {useOrganization} from 'sentry/utils/useOrganization';

// Content type Relay tags Perfetto system traces with when forwarding them as
// profile-chunk attachments. Used to label these attachments and to offer
// opening them in the Perfetto UI.
// https://github.com/getsentry/relay/blob/d4526eabd7f5579ecfc6aa53ce5227d6fd493136/relay-server/src/envelope/content_type.rs#L65
const PERFETTO_TRACE_CONTENT_TYPE = 'application/x-perfetto-trace';

const profileChunkWindowParsers = {
  end: parseAsString.withDefault(''),
  profilerId: parseAsString.withDefault(''),
  start: parseAsString.withDefault(''),
};

interface ProfileChunkAttachment {
  chunkId: string;
  contentType: string | null;
  dateAdded: string;
  id: string;
  name: string;
  profilerId: string;
}

function getDownloadUrl(
  organization: Organization,
  project: Project,
  attachment: ProfileChunkAttachment
): string {
  return resolveHostname(
    `/api/0/projects/${organization.slug}/${project.slug}/profiling/chunks/${attachment.profilerId}/${attachment.chunkId}/attachments/${attachment.id}/?download=1`
  );
}

async function handleOpenInPerfetto(
  organization: Organization,
  project: Project,
  attachment: ProfileChunkAttachment
) {
  trackAnalytics('profiling_views.flamegraph.click.open_in_perfetto', {organization});

  try {
    const result = await openInPerfetto({
      fileName: attachment.name,
      url: getDownloadUrl(organization, project, attachment),
    });
    if (result === 'blocked') {
      toast.error(
        t('Your browser blocked the Perfetto tab. Allow popups for Sentry and try again.')
      );
    }
  } catch (error) {
    Sentry.captureException(error);
    toast.error(
      t('Could not open the trace in Perfetto. Try again or download the file.')
    );
  }
}

function getAttachmentMenuItem(
  organization: Organization,
  project: Project,
  attachment: ProfileChunkAttachment
): MenuItemProps {
  const isPerfettoTrace = attachment.contentType === PERFETTO_TRACE_CONTENT_TYPE;
  const type = isPerfettoTrace ? t('Perfetto Trace') : t('Attachment');

  return {
    key: attachment.id,
    label: `${type}: ${getShortEventId(attachment.chunkId)} / ${attachment.name}`,
    children: [
      {
        key: `${attachment.id}-perfetto`,
        label: t('Open in Perfetto'),
        leadingItems: <IconOpen variant="muted" />,
        onAction: () => handleOpenInPerfetto(organization, project, attachment),
        hidden: !isPerfettoTrace,
      },
      {
        key: `${attachment.id}-download`,
        label: t('Download'),
        leadingItems: <IconDownload variant="muted" />,
        externalHref: getDownloadUrl(organization, project, attachment),
      },
    ],
  };
}

/**
 * Lists the attachments (e.g. Perfetto traces) for the profiler currently in
 * view and lets the user download them or open Perfetto traces in the Perfetto
 * UI. Renders nothing unless there is at least one attachment across the
 * visible chunks.
 *
 * Listing is unscoped, but reading the file requires the org's attachments role
 * (enforced by the download endpoint), so the controls are disabled with a
 * tooltip when the viewer lacks it.
 */
export function ProfileChunkAttachmentsButton() {
  const organization = useOrganization();
  const project = useCurrentProjectFromRouteParam();
  const hasAttachmentRole = hasEveryAccess(['attachment:read'], {organization});

  const [{profilerId, start, end}] = useQueryStates(profileChunkWindowParsers);

  const enabled = Boolean(project && profilerId && start && end);

  const {data: attachments} = useQuery(
    apiOptions.as<ProfileChunkAttachment[]>()(
      '/organizations/$organizationIdOrSlug/profiling/chunk-attachments/',
      {
        path: enabled ? {organizationIdOrSlug: organization.slug} : skipToken,
        query: {
          project: project?.id,
          profiler_id: profilerId,
          // Match the exact window the flamegraph resolved its chunks from.
          start: start ? new Date(start).toISOString() : undefined,
          end: end ? new Date(end).toISOString() : undefined,
        },
        staleTime: 30_000,
      }
    )
  );

  if (!project || !attachments || attachments.length === 0) {
    return null;
  }

  return (
    <DropdownMenu
      size="xs"
      trigger={triggerProps => (
        <OverlayTrigger.Button
          {...triggerProps}
          tooltipProps={
            hasAttachmentRole
              ? undefined
              : {
                  title: t(
                    'Insufficient permissions. Ask your org admin to download attachments on your behalf or grant you the required permission.'
                  ),
                }
          }
        >
          {t('Attachments')}
        </OverlayTrigger.Button>
      )}
      disabled={!hasAttachmentRole}
      position="bottom-end"
      items={attachments.map(attachment =>
        getAttachmentMenuItem(organization, project, attachment)
      )}
    />
  );
}
