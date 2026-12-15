import {IconDelete} from '@sentry/icons/delete';
import {IconEdit} from '@sentry/icons/edit';

import {Button} from '@sentry/scraps/button';
import {InfoText} from '@sentry/scraps/info';
import {Flex} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';

import {t} from 'sentry/locale';

import type {BigNumUnits} from 'getsentry/views/spendAllocations/utils';
import {bigNumFormatter} from 'getsentry/views/spendAllocations/utils';

import type {SpendAllocation} from './types';

type AllocationRowProps = {
  allocation: SpendAllocation;
  deleteAction: (e: React.MouseEvent) => void;
  metricUnit: BigNumUnits;
  openForm: (e: React.MouseEvent) => void;
};

export function AllocationRow({
  allocation,
  deleteAction,
  metricUnit,
  openForm,
}: AllocationRowProps) {
  return (
    <Table.Row>
      <Table.RowCell>{allocation.targetSlug}</Table.RowCell>
      <Table.RowCell>
        <InfoText variant="inherit" title={allocation.reservedQuantity.toLocaleString()}>
          {bigNumFormatter(allocation.reservedQuantity, undefined, metricUnit)}
        </InfoText>
      </Table.RowCell>
      <Table.RowCell>
        <InfoText
          variant={
            allocation.consumedQuantity > allocation.reservedQuantity
              ? 'danger'
              : 'inherit'
          }
          title={(allocation.consumedQuantity > allocation.reservedQuantity
            ? `${allocation.consumedQuantity} (${
                allocation.consumedQuantity - allocation.reservedQuantity
              } over)`
            : allocation.consumedQuantity
          ).toLocaleString()}
        >
          {bigNumFormatter(allocation.consumedQuantity, 2, metricUnit)}
        </InfoText>
      </Table.RowCell>
      <Table.RowCell justify="end">
        <Flex gap="md">
          {allocation.targetType !== 'Organization' && (
            <Button
              aria-label={t('Edit')}
              icon={<IconEdit />}
              size="xs"
              onClick={openForm}
            />
          )}
          {allocation.targetType !== 'Organization' && (
            <Button
              aria-label={t('Delete')}
              icon={<IconDelete />}
              size="xs"
              onClick={deleteAction}
              variant="danger"
            />
          )}
        </Flex>
      </Table.RowCell>
    </Table.Row>
  );
}
