import {IconDelete} from '@sentry/icons/delete';
import {IconEdit} from '@sentry/icons/edit';

import {Button} from '@sentry/scraps/button';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex} from '@sentry/scraps/layout';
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
      <AllocationCell>{allocation.targetSlug}</AllocationCell>
      <AllocationCell>
        <InfoText variant="inherit" title={allocation.reservedQuantity.toLocaleString()}>
          {bigNumFormatter(allocation.reservedQuantity, undefined, metricUnit)}
        </InfoText>
      </AllocationCell>
      <AllocationCell>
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
      </AllocationCell>
      <AllocationCell>
        <Flex justify="end" gap="md">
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
      </AllocationCell>
    </Table.Row>
  );
}

function AllocationCell({children, ...props}: React.ComponentProps<typeof Table.Cell>) {
  return (
    <Table.Cell {...props}>
      <Container padding="xl">{children}</Container>
    </Table.Cell>
  );
}
