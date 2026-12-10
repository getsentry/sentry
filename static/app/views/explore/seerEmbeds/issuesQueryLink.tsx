import {IconIssues} from '@sentry/icons/issues';

import {t} from 'sentry/locale';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  ResourceLink,
  type ResourceLinkFormatProps,
} from 'sentry/views/seer/markdown/embeds/components/resourceLink';
import type {EmbedOutput} from 'sentry/views/seer/markdown/embeds/utils';

export function getIssuesQueryHref(
  {
    query,
    sort,
    projects,
    environments,
    statsPeriod,
    start,
    end,
  }: EmbedOutput<'issuesQuery'>,
  organizationSlug: string
) {
  return qs.stringifyUrl({
    url: normalizeUrl(`/organizations/${organizationSlug}/issues/`),
    query: {
      query,
      sort,
      project: projects,
      environment: environments,
      statsPeriod,
      start,
      end,
    },
  });
}

export function IssuesQueryLink({
  format,
  ...props
}: EmbedOutput<'issuesQuery'> & ResourceLinkFormatProps) {
  const organization = useOrganization();

  return (
    <ResourceLink
      format={format}
      icon={IconIssues}
      href={getIssuesQueryHref(props, organization.slug)}
      title={props.title ?? t('Issue search')}
    />
  );
}
