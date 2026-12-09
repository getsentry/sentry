// PROTOTYPE (not for merge): lists WASM source maps, which are stored as debug
// files, on the Source Maps settings page. Same query as the ProGuard page,
// filtered to the `wasmsourcemap` format.
import {useQuery} from '@tanstack/react-query';

import {LinkButton} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import type {TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';

import {FileSize} from 'sentry/components/fileSize';
import {SimpleTable} from 'sentry/components/tables/simpleTable';
import {t, tct} from 'sentry/locale';
import type {DebugFile} from 'sentry/types/debugFiles';
import type {Project} from 'sentry/types/project';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {resolveHostname} from 'sentry/utils/api/resolveHostname';
import {useOrganization} from 'sentry/utils/useOrganization';

const COLUMNS: TableColumnConfig[] = [
  {key: 'debugId', width: 'minmax(220px, 1fr)'},
  {key: 'name', width: 'max-content'},
  {key: 'uploaded', width: 'max-content'},
  {key: 'size', width: 'max-content'},
  {key: 'actions', width: 'max-content'},
];

export function WasmSourceMaps({project}: {project: Project}) {
  const organization = useOrganization();
  const {data: maps, isPending} = useQuery(
    apiOptions.as<DebugFile[]>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/files/dsyms/',
      {
        path: {organizationIdOrSlug: organization.slug, projectIdOrSlug: project.slug},
        query: {file_formats: 'wasmsourcemap'},
        staleTime: 0,
      }
    )
  );

  return (
    <Stack gap="md" padding="2xl 0 0 0">
      <Heading as="h3">{t('WebAssembly Source Maps')}</Heading>
      <Text as="p" variant="muted">
        {tct(
          'Source maps for WebAssembly modules are stored as debug files, so Sentry can use them for native stack frames. They are also listed under [link:Debug Files].',
          {
            link: (
              <Link
                to={`/settings/${organization.slug}/projects/${project.slug}/debug-symbols/`}
              />
            ),
          }
        )}
      </Text>
      <SimpleTable
        columns={COLUMNS}
        header={
          <SimpleTable.HeaderRow>
            <SimpleTable.HeaderCell>{t('Debug ID')}</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>{t('File')}</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>{t('Uploaded')}</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>{t('Size')}</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell />
          </SimpleTable.HeaderRow>
        }
      >
        {isPending && <SimpleTable.Loading />}
        {!isPending && maps?.length === 0 && (
          <SimpleTable.Empty>
            {t('There are no WebAssembly source maps for this project.')}
          </SimpleTable.Empty>
        )}
        {maps?.map(map => (
          <SimpleTable.Row key={map.id}>
            <SimpleTable.RowCell align="start">
              <Text monospace>{map.debugId}</Text>
            </SimpleTable.RowCell>
            <SimpleTable.RowCell>{map.objectName}</SimpleTable.RowCell>
            <SimpleTable.RowCell>
              <DateTime date={map.dateCreated} />
            </SimpleTable.RowCell>
            <SimpleTable.RowCell justify="end">
              <FileSize bytes={map.size} />
            </SimpleTable.RowCell>
            <SimpleTable.RowCell justify="end">
              <LinkButton
                size="xs"
                href={resolveHostname(
                  `/api/0/projects/${organization.slug}/${project.slug}/files/dsyms/?id=${encodeURIComponent(map.id)}`
                )}
              >
                {t('Download')}
              </LinkButton>
            </SimpleTable.RowCell>
          </SimpleTable.Row>
        ))}
      </SimpleTable>
    </Stack>
  );
}
