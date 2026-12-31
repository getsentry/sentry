import {IconDownload} from '@sentry/icons/download';
import {useQuery} from '@tanstack/react-query';

import {LinkButton} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';

import {useRole} from 'sentry/components/acl/useRole';
import {FileSize} from 'sentry/components/fileSize';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tct} from 'sentry/locale';
import type {DebugFile} from 'sentry/types/debugFiles';
import type {DetailedProject, Project} from 'sentry/types/project';
import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {resolveHostname} from 'sentry/utils/api/resolveHostname';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * Debug file format of a WebAssembly source map. Sentry stores these maps as
 * debug files, not artifact bundles, because WebAssembly frames are
 * symbolicated by the native pipeline.
 */
const WASM_SOURCE_MAP_FORMAT = 'wasmsourcemap';

/**
 * Keeps only the source maps: a server that doesn't know the format yet
 * ignores the filter and returns every debug file. Defined once, so React
 * Query can skip it when the data hasn't changed.
 */
const selectWasmSourceMaps = ({json}: ApiResponse<DebugFile[]>) =>
  json.filter(file => file.symbolType === WASM_SOURCE_MAP_FORMAT);

const COLUMNS: TableColumnConfig[] = [
  {key: 'debugId', width: 'minmax(220px, 1fr)'},
  {key: 'file', width: 'max-content'},
  {key: 'size', width: 'max-content'},
  {key: 'actions', width: 'max-content'},
];

/**
 * Fetches the project's most recent WebAssembly source maps, which are
 * stored as debug files.
 */
export function useWasmSourceMaps(project: Project) {
  const organization = useOrganization();
  return useQuery({
    ...apiOptions.as<DebugFile[]>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/files/dsyms/',
      {
        path: {organizationIdOrSlug: organization.slug, projectIdOrSlug: project.slug},
        query: {file_formats: WASM_SOURCE_MAP_FORMAT},
        staleTime: 0,
      }
    ),
    select: selectWasmSourceMaps,
  });
}

interface Props {
  project: Project | DetailedProject;
  /** From {@link useWasmSourceMaps}. */
  sourceMaps: DebugFile[];
}

/**
 * Lists the project's WebAssembly source maps on the Source Maps settings
 * page. They are also listed, and managed, under Debug Files.
 *
 * Renders nothing when there are none, so projects without WebAssembly see
 * no change.
 */
export function WasmSourceMaps({project, sourceMaps}: Props) {
  const organization = useOrganization();
  // A project can override the organization's Debug Files Access role, as the
  // download endpoint does. The settings page passes the detailed project.
  const {hasRole, roleRequired} = useRole({
    role: 'debugFilesRole',
    project: 'debugFilesRole' in project ? project : undefined,
  });

  if (sourceMaps.length === 0) {
    return null;
  }

  const debugFilesUrl = `/settings/${organization.slug}/projects/${project.slug}/debug-symbols/`;

  return (
    <Stack gap="md" padding="2xl 0 0 0">
      <Heading as="h3">{t('WebAssembly Source Maps')}</Heading>
      <Text as="p" variant="muted">
        {tct(
          'Source maps of WebAssembly modules are stored as debug files, so Sentry can symbolicate their stack frames. These are the most recent ones; see [link:Debug Files] for all of them.',
          {link: <Link to={debugFilesUrl} />}
        )}
      </Text>
      <Table
        columns={COLUMNS}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>{t('Debug ID')}</Table.HeaderCell>
            <Table.HeaderCell>{t('File')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Size')}</Table.HeaderCell>
            <Table.HeaderCell />
          </Table.HeaderRow>
        }
      >
        {sourceMaps.map(sourceMap => (
          <Table.Row key={sourceMap.id}>
            <Table.RowCell align="start">
              <Stack gap="xs">
                <Text monospace>{sourceMap.debugId}</Text>
                <Text size="sm" variant="muted">
                  <TimeSince date={sourceMap.dateCreated} />
                </Text>
              </Stack>
            </Table.RowCell>
            <Table.RowCell>{sourceMap.objectName}</Table.RowCell>
            <Table.RowCell justify="end">
              <FileSize bytes={sourceMap.size} />
            </Table.RowCell>
            <Table.RowCell justify="end">
              <LinkButton
                size="sm"
                icon={<IconDownload size="sm" />}
                disabled={!hasRole}
                href={resolveHostname(
                  `/api/0/projects/${organization.slug}/${project.slug}/files/dsyms/?id=${encodeURIComponent(sourceMap.id)}`
                )}
                aria-label={t('Download Source Map')}
                tooltipProps={{
                  // LinkButton disables its tooltip only when the title is empty.
                  'aria-label': t('Source map permissions'),
                  title: hasRole
                    ? undefined
                    : tct(
                        'Source maps can only be downloaded by users with organization [role] role[orHigher]. This can be changed in [settingsLink:Debug Files Access] settings.',
                        {
                          role: roleRequired,
                          orHigher: roleRequired === 'owner' ? '' : ` ${t('or higher')}`,
                          settingsLink: (
                            <Link to={`/settings/${organization.slug}/#debugFilesRole`} />
                          ),
                        }
                      ),
                }}
              />
            </Table.RowCell>
          </Table.Row>
        ))}
      </Table>
    </Stack>
  );
}
