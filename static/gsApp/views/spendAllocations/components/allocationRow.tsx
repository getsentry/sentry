import {IconDelete} from '@sentry/icons/delete';
import {IconEdit} from '@sentry/icons/edit';

import {Button} from '@sentry/scraps/button';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex} from '@sentry/scraps/layout';
import {TableCore} from '@sentry/scraps/table';

import {t} from 'sentry/locale';

import {displayPrice} from 'getsentry/utils/billing';
import type {BigNumUnits} from 'getsentry/views/spendAllocations/utils';
import {bigNumFormatter} from 'getsentry/views/spendAllocations/utils';

import {Centered, Divider, HalvedWithDivider} from './styles';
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
    <TableCore.Row>
      <AllocationCell>{allocation.targetSlug}</AllocationCell>
      <AllocationCell />
      <AllocationCell>
        <HalvedWithDivider>
          {allocation.costPerItem === 0 && (
            <Centered>
              <InfoText
                variant="inherit"
                title={t('Cost per event is unavailable for base plans')}
              >
                N/A
              </InfoText>
            </Centered>
          )}
          {allocation.costPerItem > 0 && (
            <Centered>
              {displayPrice({
                cents: allocation.costPerItem * allocation.reservedQuantity,
              })}
            </Centered>
          )}
          <Centered>
            <Divider />
          </Centered>
          <Centered>
            <InfoText
              variant="inherit"
              title={allocation.reservedQuantity.toLocaleString()}
            >
              {bigNumFormatter(allocation.reservedQuantity, undefined, metricUnit)}
            </InfoText>
          </Centered>
        </HalvedWithDivider>
      </AllocationCell>
      <AllocationCell />
      <AllocationCell>
        <HalvedWithDivider>
          {allocation.costPerItem === 0 && (
            <Centered>
              <InfoText
                variant="inherit"
                title={t('Cost per event is unavailable for base plans')}
              >
                N/A
              </InfoText>
            </Centered>
          )}
          {allocation.costPerItem > 0 && (
            <Centered>
              {displayPrice({
                cents: allocation.costPerItem * allocation.consumedQuantity,
              })}
            </Centered>
          )}
          <Centered>
            <Divider />
          </Centered>
          <Centered>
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
          </Centered>
        </HalvedWithDivider>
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
    </TableCore.Row>
  );
}

function AllocationCell({
  children,
  ...props
}: React.ComponentProps<typeof TableCore.Cell>) {
  return (
    <TableCore.Cell {...props}>
      <Container padding="xl">{children}</Container>
    </TableCore.Cell>
  );
}
