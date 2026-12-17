import {Fragment, useCallback, useMemo} from 'react';
import {useNavigate} from 'react-router';
import styled from '@emotion/styled';
import {IconClock} from '@sentry/icons/clock';
import {IconDownload} from '@sentry/icons/download';
import {keepPreviousData, useQuery} from '@tanstack/react-query';
import {parseAsString, useQueryStates} from 'nuqs';

import {Tag} from '@sentry/scraps/badge';
import {LinkButton} from '@sentry/scraps/button';
import {Flex} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Tooltip} from '@sentry/scraps/tooltip';

import {useRole} from 'sentry/components/acl/useRole';
import {FileSize} from 'sentry/components/fileSize';
import {SearchBar} from 'sentry/components/searchBar';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tct} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import type {Artifact, Release} from 'sentry/types/release';
import type {DebugIdBundleArtifact} from 'sentry/types/sourceMaps';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {resolveHostname} from 'sentry/utils/api/resolveHostname';
import {getPaginationProps} from 'sentry/utils/pagination';
import {isUUID} from 'sentry/utils/string/isUUID';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

import {DebugIdBundleDeleteButton} from './debugIdBundleDeleteButton';
import {DebugIdBundleDetails} from './debugIdBundleDetails';
import {LegacyReleaseFilesAlert} from './legacyReleaseFilesAlert';
import {useDeleteDebugIdBundle} from './useDeleteDebugIdBundle';

enum DebugIdBundleArtifactType {
  INVALID = 0,
  SOURCE = 1,
  MINIFIED_SOURCE = 2,
  SOURCE_MAP = 3,
  INDEXED_RAM_BUNDLE = 4,
}

const debugIdBundleTypeLabels: Record<number, string> = {
  [DebugIdBundleArtifactType.INVALID]: t('Invalid'),
  [DebugIdBundleArtifactType.SOURCE]: t('Source'),
  [DebugIdBundleArtifactType.MINIFIED_SOURCE]: t('Minified'),
  [DebugIdBundleArtifactType.SOURCE_MAP]: t('Source Map'),
  [DebugIdBundleArtifactType.INDEXED_RAM_BUNDLE]: t('Indexed RAM Bundle'),
};

function ArtifactsTableRow({
  name,
  downloadUrl,
  size,
  type,
  orgSlug,
  artifactColumnDetails,
}: {
  artifactColumnDetails: React.ReactNode;
  downloadUrl: string;
  name: string;
  orgSlug: string;
  size: number;
  type?: string;
}) {
  const {hasRole, roleRequired: downloadRole} = useRole({role: 'debugFilesRole'});

  return (
    <Table.Row>
      <ArtifactColumn align="stretch" direction="column" justify="center">
        <Flex justify="start" align="center">
          {name || `(${t('empty')})`}
        </Flex>
        {artifactColumnDetails}
      </ArtifactColumn>
      {type && <AlignedRightColumn>{type}</AlignedRightColumn>}
      <AlignedRightColumn>
        <FileSize bytes={size} />
      </AlignedRightColumn>
      <Table.RowCell justify="end">
        <Tooltip
          title={tct(
            'Artifacts can only be downloaded by users with organization [downloadRole] role[orHigher]. This can be changed in [settingsLink:Debug Files Access] settings.',
            {
              downloadRole,
              orHigher: downloadRole === 'owner' ? '' : ` ${t('or higher')}`,
              settingsLink: <Link to={`/settings/${orgSlug}/#debugFilesRole`} />,
            }
          )}
          disabled={hasRole}
        >
          <LinkButton
            size="sm"
            icon={<IconDownload size="sm" />}
            disabled={!hasRole}
            href={downloadUrl}
            tooltipProps={{title: hasRole ? t('Download Artifact') : undefined}}
            aria-label={t('Download Artifact')}
          />
        </Tooltip>
      </Table.RowCell>
    </Table.Row>
  );
}

type Props = {bundleId: string; project: Project};

export function SourceMapsDetails({bundleId, project}: Props) {
  const organization = useOrganization();
  const navigate = useNavigate();
  const [queryParams, setQueryParams] = useQueryStates({
    query: parseAsString,
    cursor: parseAsString,
  });

  const query = queryParams.query || undefined;
  const cursor = queryParams.cursor || undefined;

  const isDebugIdBundle = isUUID(bundleId);

  const {data: artifactsResponse, isPending: artifactsLoading} = useQuery({
    ...apiOptions.as<Artifact[]>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/releases/$version/files/',
      {
        path: {
          organizationIdOrSlug: organization.slug,
          projectIdOrSlug: project.slug,
          version: bundleId,
        },
        query: {query, cursor},
        staleTime: 0,
      }
    ),
    select: selectJsonWithHeaders,
    placeholderData: keepPreviousData,
    enabled: !isDebugIdBundle,
  });

  const artifactsData = artifactsResponse?.json;

  const {
    data: debugIdBundlesArtifactsResponse,
    isPending: debugIdBundlesArtifactsLoading,
  } = useQuery({
    ...apiOptions.as<DebugIdBundleArtifact>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/artifact-bundles/$bundleId/files/',
      {
        path: {
          organizationIdOrSlug: organization.slug,
          projectIdOrSlug: project.slug,
          bundleId,
        },
        query: {query, cursor},
        staleTime: 0,
      }
    ),
    select: selectJsonWithHeaders,
    placeholderData: keepPreviousData,
    enabled: isDebugIdBundle,
  });

  const debugIdBundlesArtifacts = debugIdBundlesArtifactsResponse?.json;

  const releaseVersions = debugIdBundlesArtifacts?.associations.map(
    association => `"${association.release}"`
  );

  const {data: releasesData, isPending: releasesLoading} = useQuery({
    ...apiOptions.as<Release[]>()('/organizations/$organizationIdOrSlug/releases/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {project: [project.id], query: `release:[${releaseVersions?.join(',')}]`},
      staleTime: Infinity,
    }),
    retry: false,
    enabled: !!releaseVersions?.length,
  });

  const debugIdBundlesArtifactsData = useMemo(() => {
    if (releasesLoading) {
      return debugIdBundlesArtifacts;
    }

    if (!debugIdBundlesArtifacts) {
      return;
    }

    const existingReleaseNames = new Set((releasesData ?? []).map(r => r.version));

    return {
      ...debugIdBundlesArtifacts,
      associations: debugIdBundlesArtifacts.associations.map(association => ({
        ...association,
        exists: existingReleaseNames.has(association.release),
      })),
    };
  }, [releasesLoading, releasesData, debugIdBundlesArtifacts]);

  const {mutate: deleteDebugIdArtifacts} = useDeleteDebugIdBundle({
    onSuccess: () =>
      navigate(`/settings/${organization.slug}/projects/${project.slug}/source-maps/`),
  });

  const handleDeleteDebugIdBundle = useCallback(() => {
    if (!debugIdBundlesArtifactsData) {
      return;
    }
    deleteDebugIdArtifacts({
      projectSlug: project.slug,
      bundleId: debugIdBundlesArtifactsData.bundleId,
    });
  }, [debugIdBundlesArtifactsData, deleteDebugIdArtifacts, project.slug]);

  const handleSearch = useCallback(
    (newQuery: string) => {
      setQueryParams({cursor: null, query: newQuery}, {history: 'push'});
    },
    [setQueryParams]
  );

  return (
    <Fragment>
      <SettingsPageHeader
        title={isDebugIdBundle ? bundleId : t('Release Bundle')}
        subtitle={!isDebugIdBundle && <VersionAndDetails>{bundleId}</VersionAndDetails>}
        action={
          isDebugIdBundle && (
            <DebugIdBundleDeleteButton size="sm" onDelete={handleDeleteDebugIdBundle} />
          )
        }
      />
      {!isDebugIdBundle && !artifactsLoading && (
        <LegacyReleaseFilesAlert
          project={project}
          deprecationDate={artifactsResponse?.headers['X-Sentry-Deprecation-Date']}
        />
      )}
      {isDebugIdBundle && debugIdBundlesArtifactsData && (
        <DebugIdBundleDetails
          debugIdBundle={debugIdBundlesArtifactsData}
          projectId={project.id}
        />
      )}
      <SearchBarWithMarginBottom
        placeholder={isDebugIdBundle ? t('Filter by Path or ID') : t('Filter by Path')}
        onSearch={handleSearch}
        query={query}
      />
      <Table
        columns={isDebugIdBundle ? ARTIFACT_COLUMNS : ARTIFACT_COLUMNS_WITHOUT_TYPE}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>{t('Artifact')}</Table.HeaderCell>
            {isDebugIdBundle && <Table.HeaderCell>{t('Type')}</Table.HeaderCell>}
            <Table.HeaderCell>{t('File Size')}</Table.HeaderCell>
            <Table.HeaderCell />
          </Table.HeaderRow>
        }
      >
        {(isDebugIdBundle ? debugIdBundlesArtifactsLoading : artifactsLoading) && (
          <Table.Loading />
        )}
        {!(isDebugIdBundle ? debugIdBundlesArtifactsLoading : artifactsLoading) &&
          (isDebugIdBundle
            ? (debugIdBundlesArtifactsData?.files ?? [])
            : (artifactsData ?? [])
          ).length === 0 && (
            <Table.Empty>
              {query
                ? t('No artifacts match your search query.')
                : t('There are no artifacts in this upload.')}
            </Table.Empty>
          )}
        {isDebugIdBundle
          ? (debugIdBundlesArtifactsData?.files ?? []).map(data => {
              const downloadUrl = resolveHostname(
                `/api/0/projects/${organization.slug}/${project.slug}/artifact-bundles/${encodeURIComponent(bundleId)}/files/${data.id}/?download=1`
              );

              return (
                <ArtifactsTableRow
                  key={data.id}
                  size={data.fileSize}
                  name={data.filePath}
                  type={debugIdBundleTypeLabels[data.fileType]}
                  downloadUrl={downloadUrl}
                  orgSlug={organization.slug}
                  artifactColumnDetails={
                    <Fragment>
                      {data.sourcemap ? (
                        <div>
                          <SubText>{t('Sourcemap Reference:')}</SubText> {data.sourcemap}
                        </div>
                      ) : null}
                      {data.debugId ? (
                        <div>
                          <SubText>{t('Debug ID:')}</SubText> {data.debugId}
                        </div>
                      ) : null}
                    </Fragment>
                  }
                />
              );
            })
          : artifactsData?.map(data => {
              const downloadUrl = resolveHostname(
                `/api/0/projects/${organization.slug}/${project.slug}/releases/${encodeURIComponent(bundleId)}/files/${data.id}/?download=1`
              );

              return (
                <ArtifactsTableRow
                  key={data.id}
                  size={data.size}
                  name={data.name}
                  downloadUrl={downloadUrl}
                  orgSlug={organization.slug}
                  artifactColumnDetails={
                    <Flex align="center" marginTop="md" width="100%">
                      <TimeWrapper>
                        <IconClock size="sm" />
                        <TimeSince date={data.dateCreated} />
                      </TimeWrapper>
                      <Tooltip
                        title={data.dist ? undefined : t('No distribution set')}
                        skipWrapper
                      >
                        <StyledTag variant={data.dist ? 'info' : 'muted'}>
                          {data.dist ?? t('none')}
                        </StyledTag>
                      </Tooltip>
                    </Flex>
                  }
                />
              );
            })}
      </Table>
      <Pagination
        {...getPaginationProps(
          isDebugIdBundle
            ? (debugIdBundlesArtifactsResponse?.headers.Link ?? '')
            : (artifactsResponse?.headers.Link ?? '')
        )}
      />
    </Fragment>
  );
}

const ARTIFACT_COLUMNS: TableColumnConfig[] = [
  {key: 'artifact', width: 'minmax(220px, 1fr)'},
  {key: 'type', width: 'minmax(120px, max-content)'},
  {key: 'fileSize', width: 'minmax(120px, max-content)'},
  {key: 'actions', width: 'minmax(74px, max-content)'},
];

const ARTIFACT_COLUMNS_WITHOUT_TYPE = ARTIFACT_COLUMNS.filter(
  column => column.key !== 'type'
);

const SearchBarWithMarginBottom = styled(SearchBar)`
  margin-bottom: ${p => p.theme.space['2xl']};
`;

const ArtifactColumn = styled(Table.RowCell)`
  overflow-wrap: break-word;
  word-break: break-all;
  line-height: 140%;
`;

const AlignedRightColumn = styled(Table.RowCell)`
  display: flex;
  justify-content: flex-end;
  text-align: right;
  align-items: center;
  color: ${p => p.theme.tokens.content.secondary};
`;

const TimeWrapper = styled('div')`
  display: grid;
  gap: ${p => p.theme.space.xs};
  grid-template-columns: min-content 1fr;
  font-size: ${p => p.theme.font.size.md};
  align-items: center;
  color: ${p => p.theme.tokens.content.secondary};
`;

const StyledTag = styled(Tag)`
  margin-left: ${p => p.theme.space.md};
`;

const SubText = styled('span')`
  color: ${p => p.theme.tokens.content.secondary};
`;

const VersionAndDetails = styled('div')`
  display: flex;
  flex-direction: column;
  gap: ${p => p.theme.space.md};
  word-break: break-word;
`;
