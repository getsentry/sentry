import {Fragment, useCallback, useMemo, useState} from 'react';
import {css, useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconDelete} from '@sentry/icons/delete';
import {IconUpload} from '@sentry/icons/upload';
import {keepPreviousData, useQuery} from '@tanstack/react-query';
import {parseAsString, useQueryStates} from 'nuqs';

import {Button} from '@sentry/scraps/button';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {Confirm} from '@sentry/scraps/confirm';
import {DateTime} from '@sentry/scraps/dateTime';
import {Grid, Container} from '@sentry/scraps/layout';
import {ExternalLink, Link} from '@sentry/scraps/link';
import {Pagination} from '@sentry/scraps/pagination';
import {Tooltip} from '@sentry/scraps/tooltip';

import {Access} from 'sentry/components/acl/access';
import {EmptyMessage} from 'sentry/components/emptyMessage';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Panel} from 'sentry/components/panels/panel';
import {SearchBar} from 'sentry/components/searchBar';
import {KeyValueTableDataRow} from 'sentry/components/tables/keyValueTable';
import {t, tct} from 'sentry/locale';
import type {KeyValueListData} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import type {Release, SourceMapsArchive} from 'sentry/types/release';
import type {DebugIdBundle, DebugIdBundleAssociation} from 'sentry/types/sourceMaps';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getPaginationProps} from 'sentry/utils/pagination';
import {isReactNativePlatform} from 'sentry/utils/platform';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

import {AssociatedReleases} from './associatedReleases';
import {getSourceMapsDocsLink, LegacyReleaseFilesAlert} from './legacyReleaseFilesAlert';
import {useDeleteDebugIdBundle} from './useDeleteDebugIdBundle';
import {useWasmSourceMaps, WasmSourceMaps} from './wasmSourceMaps';

type Props = {project: Project};

type SourceMapUpload = {
  associations: DebugIdBundleAssociation[];
  date: string;
  dateModified: string;
  fileCount: number;
  id: string; // bundleId or release name
  type: 'debugId' | 'release';
};

function mergeReleaseAndDebugIdBundles(
  releases: SourceMapsArchive[] | undefined,
  debugIdBundles: DebugIdBundle[] | undefined
): SourceMapUpload[] {
  const debugIdUploads: SourceMapUpload[] = (debugIdBundles ?? []).map(debugIdBundle => ({
    ...debugIdBundle,
    id: debugIdBundle.bundleId,
    type: 'debugId',
  }));

  const nonEmptyReleases = (releases ?? []).filter(release => release.fileCount > 0);
  const releaseUploads: SourceMapUpload[] = nonEmptyReleases.map(release => ({
    associations: [{dist: null, release: release.name}],
    date: release.date,
    dateModified: release.date,
    fileCount: release.fileCount,
    type: 'release',
    id: release.name,
  }));

  return [...debugIdUploads, ...releaseUploads];
}

interface UseSourceMapUploadsProps {
  cursor: string | undefined;
  organization: Organization;
  project: Project;
  query: string | undefined;
}

function useSourceMapUploads({
  organization,
  project,
  query,
  cursor,
}: UseSourceMapUploadsProps) {
  const {
    data: archivesResponse,
    isPending: archivesLoading,
    refetch: archivesRefetch,
  } = useQuery({
    ...apiOptions.as<SourceMapsArchive[]>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/files/source-maps/',
      {
        path: {organizationIdOrSlug: organization.slug, projectIdOrSlug: project.slug},
        query: {query, cursor, sortBy: '-date_added'},
        staleTime: 0,
      }
    ),
    select: selectJsonWithHeaders,
    placeholderData: keepPreviousData,
  });

  const archivesData = archivesResponse?.json;

  const {
    data: debugIdBundlesResponse,
    isPending: debugIdBundlesLoading,
    refetch: debugIdBundlesRefetch,
  } = useQuery({
    ...apiOptions.as<DebugIdBundle[]>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/files/artifact-bundles/',
      {
        path: {organizationIdOrSlug: organization.slug, projectIdOrSlug: project.slug},
        query: {query, cursor, sortBy: '-date_added'},
        staleTime: 0,
      }
    ),
    select: selectJsonWithHeaders,
    placeholderData: keepPreviousData,
  });

  const debugIdBundlesData = debugIdBundlesResponse?.json;

  const mergedData = mergeReleaseAndDebugIdBundles(archivesData, debugIdBundlesData);
  const releaseVersions = mergedData.flatMap(data =>
    data.associations.map(association => `"${association.release}"`)
  );

  const {data: releasesData, isPending: releasesLoading} = useQuery({
    ...apiOptions.as<Release[]>()('/organizations/$organizationIdOrSlug/releases/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {project: [project.id], query: `release:[${releaseVersions.join(',')}]`},
      staleTime: Infinity,
    }),
    retry: false,
    enabled: !debugIdBundlesLoading && !archivesLoading,
  });

  const existingReleaseNames = new Set((releasesData ?? []).map(r => r.version));

  return {
    data: releasesLoading
      ? mergedData
      : mergedData.map(data => ({
          ...data,
          associations: data.associations.map(association => ({
            ...association,
            exists: existingReleaseNames.has(association.release),
          })),
        })),
    pageLinks:
      debugIdBundlesResponse?.headers.Link ?? archivesResponse?.headers.Link ?? '',
    releaseFilesDeprecationDate: archivesResponse?.headers['X-Sentry-Deprecation-Date'],
    isPending: archivesLoading || debugIdBundlesLoading,
    refetch: () => {
      archivesRefetch();
      debugIdBundlesRefetch();
    },
  };
}

export function SourceMapsList({project}: Props) {
  const organization = useOrganization();
  const [queryParams, setQueryParams] = useQueryStates({
    query: parseAsString,
    cursor: parseAsString,
  });

  const query = queryParams.query || undefined;
  const cursor = queryParams.cursor || undefined;

  const {
    data: sourceMapUploads,
    pageLinks,
    releaseFilesDeprecationDate,
    isPending,
    refetch,
  } = useSourceMapUploads({organization, project, query, cursor});
  const wasm = useWasmSourceMaps(project);

  const {mutate: deleteSourceMaps} = useDeleteDebugIdBundle({onSuccess: () => refetch()});

  const handleSearch = useCallback(
    (newQuery: string) => {
      setQueryParams({cursor: null, query: newQuery}, {history: 'push'});
    },
    [setQueryParams]
  );

  const docsLink = getSourceMapsDocsLink(project);
  const hasReleaseFiles = sourceMapUploads.some(upload => upload.type === 'release');

  return (
    <Fragment>
      <SettingsPageHeader
        title={t('Source Map Uploads')}
        subtitle={tct(
          'These source map archives help Sentry identify where to look when code is minified. By providing this information, you can get better context for your stack traces when debugging. To learn more about source maps, [link: read the docs].',
          {link: <ExternalLink href={docsLink} />}
        )}
      />
      {hasReleaseFiles && (
        <LegacyReleaseFilesAlert
          project={project}
          deprecationDate={releaseFilesDeprecationDate}
        />
      )}
      <SearchBarWithMarginBottom
        placeholder={t('Filter by Debug ID or Upload ID')}
        onSearch={handleSearch}
        query={query}
      />
      <SourceMapUploadsList
        project={project}
        sourceMapUploads={sourceMapUploads}
        isLoading={isPending}
        hasWasmSourceMaps={!!wasm.data?.length}
        isWasmPending={wasm.isPending}
        query={query}
        onClearSearch={() => handleSearch('')}
        onDelete={id => {
          deleteSourceMaps({bundleId: id, projectSlug: project.slug});
        }}
        docsLink={docsLink}
        pageLinks={pageLinks}
      />
      <WasmSourceMaps project={project} sourceMaps={wasm.data ?? []} />
    </Fragment>
  );
}

function ReactNativeCallOut() {
  const theme = useTheme();
  const [selectedTab, setSelectedTab] = useState('expo');

  return (
    <div
      css={css`
        text-align: left;
        display: grid;
        gap: ${theme.space.md};
      `}
    >
      <div>
        {tct(
          'For React Native projects, ensure you [strong:run the app in release mode] and execute the scripts below to upload source maps for both iOS and Android:',
          {strong: <strong />}
        )}
      </div>
      <CodeBlock
        dark
        language="bash"
        tabs={[
          {label: 'Expo', value: 'expo'},
          {label: 'React Native', value: 'react-native'},
        ]}
        selectedTab={selectedTab}
        onTabClick={value => setSelectedTab(value)}
      >
        {selectedTab === 'expo'
          ? '# First run this to create a build and upload source maps\n./gradlew assembleRelease\n# Then run this to test your build locally\nnpx expo run:android --variant release\n\n# iOS version (pending confirmation)\nnpx expo run:ios --configuration Release'
          : 'npx react-native run-android --mode release\nnpx react-native run-ios --mode Release'}
      </CodeBlock>
    </div>
  );
}

interface SourceMapsEmptyStateProps {
  docsLink: string;
  onClearSearch: () => void;
  project: Project;
  query?: string;
}

function SourceMapsEmptyState({
  query,
  onClearSearch,
  project,
  docsLink,
}: SourceMapsEmptyStateProps) {
  return (
    <Panel dashedBorder>
      <EmptyMessage
        title={
          query
            ? t('No source maps uploads matching your search')
            : t('No source maps uploaded')
        }
        action={
          isReactNativePlatform(project.platform) ? <ReactNativeCallOut /> : undefined
        }
      >
        {query
          ? tct(
              'Try to modify or [clear:clear] your search to see all source maps uploads.',
              {
                clear: (
                  <Button
                    variant="link"
                    aria-label={t('Clear Search')}
                    onClick={onClearSearch}
                  />
                ),
              }
            )
          : tct(
              'Source maps allow Sentry to map your production code to your source code. See our [docs:docs] to learn more about configuring your application to upload source maps to Sentry.',
              {docs: <ExternalLink href={docsLink} />}
            )}
      </EmptyMessage>
    </Panel>
  );
}

interface SourceMapUploadsListProps {
  docsLink: string;
  /** Skip the "nothing uploaded" state: the WebAssembly section lists source maps. */
  hasWasmSourceMaps: boolean;
  isLoading: boolean;
  /**
   * The WebAssembly source maps are still loading. Only the "nothing uploaded" state waits for
   * them: the request scans all of the project's debug files, which is slow for large projects.
   */
  isWasmPending: boolean;
  onClearSearch: () => void;
  onDelete: (id: string) => void;
  project: Project;
  pageLinks?: string;
  query?: string;
  sourceMapUploads?: SourceMapUpload[];
}

function SourceMapUploadsList({
  hasWasmSourceMaps,
  isWasmPending,
  onClearSearch,
  isLoading,
  sourceMapUploads,
  onDelete,
  project,
  query,
  docsLink,
  pageLinks,
}: SourceMapUploadsListProps) {
  const organization = useOrganization();

  const sourceMapUploadDetailLink = useCallback(
    (sourceMapUpload: SourceMapUpload) => {
      return `/settings/${organization.slug}/projects/${project.slug}/source-maps/${encodeURIComponent(sourceMapUpload.id)}/`;
    },
    [organization, project]
  );

  if (isLoading) {
    return <LoadingIndicator />;
  }

  if (!sourceMapUploads || sourceMapUploads.length === 0) {
    // A search with no matches still says so; the search only covers uploads.
    if (!query && isWasmPending) {
      return <LoadingIndicator />;
    }
    if (!query && hasWasmSourceMaps) {
      return null;
    }
    return (
      <SourceMapsEmptyState
        project={project}
        query={query}
        onClearSearch={onClearSearch}
        docsLink={docsLink}
      />
    );
  }

  return (
    <Fragment>
      <Grid gap="xl" columns="1fr">
        {sourceMapUploads.map(sourceMapUpload => (
          <Item key={sourceMapUpload.id}>
            <ItemHeader>
              <ItemTitle to={sourceMapUploadDetailLink(sourceMapUpload)}>
                <IconUpload />
                {tct('[date] ([fileCount] files)', {
                  date: <DateTime date={sourceMapUpload.date} year="always" />,
                  fileCount: sourceMapUpload.fileCount,
                })}
              </ItemTitle>
              <SourceMapUploadDeleteButton
                onDelete={
                  sourceMapUpload.type === 'debugId'
                    ? () => onDelete(sourceMapUpload.id)
                    : undefined
                }
              />
            </ItemHeader>
            <Container padding="md xl">
              <SourceMapUploadDetails
                sourceMapUpload={sourceMapUpload}
                projectId={project.id}
              />
            </Container>
          </Item>
        ))}
      </Grid>
      <Pagination {...getPaginationProps(pageLinks)} />
    </Fragment>
  );
}

function SourceMapUploadDetails({
  sourceMapUpload,
  projectId,
}: {
  projectId: string;
  sourceMapUpload: SourceMapUpload;
}) {
  const [showAll, setShowAll] = useState(false);
  const detailsData = useMemo<KeyValueListData>(() => {
    const rows = sourceMapUpload.associations;

    const visibleAssociations = showAll ? rows : rows.slice(0, 3);
    return [
      {key: 'id', subject: t('Upload ID'), value: sourceMapUpload.id},
      {
        key: 'releases',
        subject: t('Found in Releases'),
        actionButtonAlwaysVisible: true,
        actionButton: rows.length > 3 && (
          <Button size="xs" onClick={() => setShowAll(value => !value)}>
            {showAll ? t('Show Less') : t('Show All')}
          </Button>
        ),
        value: (
          <AssociatedReleases associations={visibleAssociations} projectId={projectId} />
        ),
      },
    ];
  }, [sourceMapUpload, showAll, projectId]);

  return (
    <Grid columns="fit-content(50%) 1fr" gap="0 lg">
      {detailsData.map(item => (
        <KeyValueTableDataRow key={item.key} item={item} variant="label" />
      ))}
    </Grid>
  );
}

interface SourceMapUploadDeleteButtonProps {
  onDelete?: () => void;
}

function SourceMapUploadDeleteButton({onDelete}: SourceMapUploadDeleteButtonProps) {
  const tooltipTitle = useCallback((hasAccess: boolean, canDelete: boolean) => {
    if (hasAccess) {
      if (canDelete) {
        return t('Delete Source Maps');
      }
      return t('Source maps cannot be deleted.');
    }
    return t('You do not have permission to delete Source Maps.');
  }, []);

  return (
    <Access access={['project:releases']}>
      {({hasAccess}) => (
        <Tooltip
          disabled={hasAccess && !!onDelete}
          title={tooltipTitle(hasAccess, !!onDelete)}
        >
          <Confirm
            onConfirm={onDelete}
            message={t('Are you sure you want to delete Source Maps?')}
            disabled={!hasAccess || !onDelete}
          >
            <Button icon={<IconDelete size="xs" />} size="xs" disabled={!hasAccess}>
              {t('Delete Source Maps')}
            </Button>
          </Confirm>
        </Tooltip>
      )}
    </Access>
  );
}

const Item = styled(Panel)`
  margin: 0;
`;

const ItemHeader = styled('div')`
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: ${p => p.theme.font.size.md};
  border-bottom: 1px solid ${p => p.theme.tokens.border.primary};
  line-height: ${p => p.theme.font.lineHeight.compressed};
  padding: ${p => p.theme.space.md} ${p => p.theme.space.xl};
`;

const ItemTitle = styled(Link)`
  display: flex;
  align-items: center;
  gap: ${p => p.theme.space.md};
`;

const SearchBarWithMarginBottom = styled(SearchBar)`
  margin-bottom: ${p => p.theme.space['2xl']};
`;
