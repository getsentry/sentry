import {IconList} from '@sentry/icons/list';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  ResourceLink,
  type ResourceLinkFormatProps,
} from 'sentry/views/seer/markdown/embeds/components/resourceLink';

import {getLogsQueryHref, type LogsQueryData} from './logsQueryUtils';

/**
 * The name the model gave the query, or a description of what it searches. The
 * block renders this as its heading, so both levels name the query the same way.
 */
export function getLogsQueryTitle(data: LogsQueryData): string {
  return (
    data.title ??
    (data.mode === 'aggregate' ? t('Aggregated log search') : t('Log search'))
  );
}

export function LogsQueryLink({
  data,
  format,
}: {data: LogsQueryData} & ResourceLinkFormatProps) {
  const organization = useOrganization();

  return (
    <ResourceLink
      format={format}
      icon={IconList}
      href={getLogsQueryHref(data, organization)}
      title={getLogsQueryTitle(data)}
    />
  );
}
