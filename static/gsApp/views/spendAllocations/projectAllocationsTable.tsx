import {useMemo} from 'react';

import {InfoText} from '@sentry/scraps/info';
import {Container} from '@sentry/scraps/layout';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';

import {t} from 'sentry/locale';
import type {DataCategory} from 'sentry/types/core';

import {getCategoryInfoFromPlural} from 'getsentry/utils/dataCategory';

import {AllocationRow} from './components/allocationRow';
import {Centered, Divider, HalvedWithDivider} from './components/styles';
import type {SpendAllocation} from './components/types';
import type {BigNumUnits} from './utils';

type Props = {
  deleteSpendAllocation: (
    selectedMetric: DataCategory | null,
    targetId: number,
    targetType: string
  ) => (e: React.MouseEvent) => void;
  metricUnit: BigNumUnits;
  openForm: (formData?: SpendAllocation) => (e: React.MouseEvent) => void;
  selectedMetric: DataCategory;
  spendAllocations?: SpendAllocation[];
};

const COLUMNS: TableColumnConfig[] = [
  {key: 'project', width: 'minmax(160px, 1fr)'},
  {key: 'allocated-label', width: 120},
  {key: 'allocated-values', width: 180},
  {key: 'consumed-label', width: 120},
  {key: 'consumed-values', width: 180},
  {key: 'actions', width: 100},
];

export function ProjectAllocationsTable({
  deleteSpendAllocation,
  metricUnit,
  openForm,
  selectedMetric,
  spendAllocations = [],
}: Props) {
  const filteredMetrics = useMemo(() => {
    const filtered = spendAllocations.filter(
      allocation =>
        allocation.billingMetric === getCategoryInfoFromPlural(selectedMetric)?.name &&
        allocation.targetType === 'Project'
    );
    // NOTE: This will NOT work once we include multiple layers. We'll need to construct a tree
    return filtered;
  }, [spendAllocations, selectedMetric]);

  return (
    <Container margin="xl 0">
      <Table
        aria-label={t('Project allocations')}
        columns={COLUMNS}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>{t('Project')}</Table.HeaderCell>
            <Table.HeaderCell align="right">
              <InfoText
                variant="inherit"
                title={t(
                  'Allocated events are guaranteed for your specified projects. If your project goes past its allocated amount, the extra events will consume the root allocation for the organization'
                )}
              >
                {t('Allocated')}
              </InfoText>
            </Table.HeaderCell>
            <Table.HeaderCell>
              <HalvedWithDivider margin="0">
                <Centered>{t('Spend')}</Centered>
                <Centered>
                  <Divider />
                </Centered>
                <Centered>{t('Events')}</Centered>
              </HalvedWithDivider>
            </Table.HeaderCell>
            <Table.HeaderCell align="right">
              <InfoText
                variant="inherit"
                title={t('Consumed events indicate your usage per allocation')}
              >
                {t('Consumed')}
              </InfoText>
            </Table.HeaderCell>
            <Table.HeaderCell>
              <HalvedWithDivider margin="0">
                <Centered>{t('Spend')}</Centered>
                <Centered>
                  <Divider />
                </Centered>
                <Centered>{t('Events')}</Centered>
              </HalvedWithDivider>
            </Table.HeaderCell>
            <Table.HeaderCell />
          </Table.HeaderRow>
        }
        scrollable
      >
        {filteredMetrics.map(a => (
          <AllocationRow
            key={a.id}
            allocation={a}
            deleteAction={deleteSpendAllocation(selectedMetric, a.targetId, a.targetType)}
            openForm={openForm(a)}
            metricUnit={metricUnit}
          />
        ))}
        {!filteredMetrics.length && <Table.Empty>{t('No allocations set')}</Table.Empty>}
      </Table>
    </Container>
  );
}
