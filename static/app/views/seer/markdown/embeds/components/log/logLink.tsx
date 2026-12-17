import {IconList} from '@sentry/icons/list';

import {t} from 'sentry/locale';
import {getShortEventId} from 'sentry/utils/events';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  ResourceLink,
  type ResourceLinkFormatProps,
} from 'sentry/views/seer/markdown/embeds/components/resourceLink';
import type {EmbedOutput} from 'sentry/views/seer/markdown/embeds/utils';

import {getLogRowUrl, toProjectId} from './logUtils';

export function LogLink({
  format,
  id,
  projectId,
  timestamp,
}: EmbedOutput<'log'> & ResourceLinkFormatProps) {
  const organization = useOrganization();
  const href = getLogRowUrl({
    organization,
    id,
    projectId: toProjectId(projectId),
    timestamp,
  });

  return (
    <ResourceLink
      format={format}
      icon={IconList}
      href={href}
      title={t('Log %s', getShortEventId(id))}
    />
  );
}
