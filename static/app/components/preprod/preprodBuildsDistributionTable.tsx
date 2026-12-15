import type {ReactNode} from 'react';
import styled from '@emotion/styled';

import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {formatNumberWithDynamicDecimalPoints} from 'sentry/utils/number/formatNumberWithDynamicDecimalPoints';
import type {BuildDetailsApiResponse} from 'sentry/views/preprod/types/buildDetailsTypes';
import {getInstallBuildPath} from 'sentry/views/preprod/utils/buildLinkUtils';

import {
  PreprodBuildsCreatedHeaderCell,
  PreprodBuildsCreatedRowCell,
  PreprodBuildsHeaderCells,
  PreprodBuildsRowCells,
} from './preprodBuildsTableCommon';
import {BuildsTableGrid, buildsTableColumns} from './preprodBuildsTableStyles';

interface PreprodBuildsDistributionTableProps {
  builds: BuildDetailsApiResponse[];
  organizationSlug: string;
  showProjectColumn: boolean;
  content?: ReactNode;
  onRowClick?: (build: BuildDetailsApiResponse) => void;
}

export function PreprodBuildsDistributionTable({
  builds,
  content,
  onRowClick,
  organizationSlug,
  showProjectColumn,
}: PreprodBuildsDistributionTableProps) {
  const rows = builds.map(build => {
    const linkUrl =
      getInstallBuildPath({organizationSlug, baseArtifactId: build.id}) ?? '';
    const isInstallable = build.distribution_info?.is_installable ?? false;
    const isRowDisabled = !isInstallable;
    const downloadCount = build.distribution_info?.download_count ?? 0;
    const RowComponent = isRowDisabled ? DisabledRow : Table.Row;

    return (
      <RowComponent key={build.id} variant={isRowDisabled ? 'faded' : 'default'}>
        <PreprodBuildsRowCells
          build={build}
          rowLink={
            isRowDisabled ? undefined : {to: linkUrl, onClick: () => onRowClick?.(build)}
          }
          showInteraction={!isRowDisabled}
          showInstallGroups
          showInstallabilityIndicator
          showProjectColumn={showProjectColumn}
        />
        <Table.RowCell>
          <Text>{formatNumberWithDynamicDecimalPoints(downloadCount, 0)}</Text>
        </Table.RowCell>
        <PreprodBuildsCreatedRowCell build={build} />
      </RowComponent>
    );
  });

  return (
    <BuildsTableGrid
      columns={buildsTableColumns(distributionTableColumns, showProjectColumn)}
      header={
        <Table.HeaderRow>
          <PreprodBuildsHeaderCells showProjectColumn={showProjectColumn} />
          <Table.HeaderCell>{t('Download Count')}</Table.HeaderCell>
          <PreprodBuildsCreatedHeaderCell />
        </Table.HeaderRow>
      }
    >
      {content ?? rows}
    </BuildsTableGrid>
  );
}

const distributionTableColumns: TableColumnConfig[] = [
  {key: 'app', width: 'minmax(250px, 2fr)'},
  {key: 'project', width: 'minmax(120px, 1fr)'},
  {key: 'build', width: 'minmax(250px, 2fr)'},
  {key: 'downloadCount', width: 'minmax(120px, 1fr)'},
  {key: 'created', width: 'minmax(80px, 120px)'},
];

const DisabledRow = styled(Table.Row)`
  [role='cell'] {
    color: ${p => p.theme.tokens.content.secondary};
    cursor: not-allowed;
    opacity: 0.5;
  }
`;
