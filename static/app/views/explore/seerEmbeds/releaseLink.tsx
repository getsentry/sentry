import {IconReleases} from '@sentry/icons/releases';

import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {formatVersion} from 'sentry/utils/versions/formatVersion';
import {makeReleasesPathname} from 'sentry/views/explore/releases/utils/pathnames';
import {
  ResourceLink,
  type ResourceLinkFormatProps,
} from 'sentry/views/seer/markdown/embeds/components/resourceLink';
import type {EmbedOutput} from 'sentry/views/seer/markdown/embeds/utils';

export function getReleaseHref(
  {version, projectId}: Pick<EmbedOutput<'release'>, 'version' | 'projectId'>,
  organization: Organization
): string {
  return qs.stringifyUrl(
    {
      url: makeReleasesPathname({organization, path: `/${encodeURIComponent(version)}/`}),
      query: {project: projectId},
    },
    {skipNull: true}
  );
}

export function ReleaseLink({
  format,
  ...props
}: EmbedOutput<'release'> & ResourceLinkFormatProps) {
  const organization = useOrganization();

  return (
    <ResourceLink
      format={format}
      icon={IconReleases}
      href={getReleaseHref(props, organization)}
      title={t('Release: %s', formatVersion(props.version))}
    />
  );
}
