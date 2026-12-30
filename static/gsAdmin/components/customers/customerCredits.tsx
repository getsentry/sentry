import styled from '@emotion/styled';
import {useQuery} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Panel} from 'sentry/components/panels/panel';
import {PanelHeader} from 'sentry/components/panels/panelHeader';
import {apiOptions} from 'sentry/utils/api/apiOptions';

import {
  formatCreditExpiry,
  openRemoveCreditModal,
} from 'admin/components/removeCreditModal';
import {displayPriceWithCents} from 'getsentry/utils/billing';

type CreditBalance = {amountCents: number; expiresAt: string | null};

export const customerCreditsApiOptions = (orgId: string) =>
  apiOptions.as<{balances: CreditBalance[]}>()(
    '/_admin/customers/$organizationIdOrSlug/balance-changes/',
    {path: {organizationIdOrSlug: orgId}, staleTime: 0}
  );

const COLUMNS: TableColumnConfig[] = [
  {key: 'amount', width: 'minmax(min-content, auto)'},
  {key: 'expires', width: 'minmax(min-content, auto)'},
  {key: 'actions', width: 'max-content'},
];

interface CustomerCreditsProps {
  canRemove: boolean;
  onRemoved: () => void;
  orgId: string;
}

export function CustomerCredits({canRemove, onRemoved, orgId}: CustomerCreditsProps) {
  const {data, isPending, isError} = useQuery(customerCreditsApiOptions(orgId));

  return (
    <Panel>
      <PanelHeader>Credits</PanelHeader>
      <CreditsTable
        aria-label="Credits"
        columns={COLUMNS}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>Remaining</Table.HeaderCell>
            <Table.HeaderCell>Expires</Table.HeaderCell>
            <Table.HeaderCell aria-label="Actions" />
          </Table.HeaderRow>
        }
      >
        {isPending ? (
          <Table.Empty>
            <LoadingIndicator />
          </Table.Empty>
        ) : isError ? (
          <Table.Error message="Failed to load the credits." />
        ) : data.balances.length === 0 ? (
          <Table.Empty>No billing platform credit</Table.Empty>
        ) : (
          data.balances.map(({amountCents, expiresAt}) => (
            <Table.Row key={expiresAt ?? 'permanent'}>
              <Table.RowCell>{displayPriceWithCents({cents: amountCents})}</Table.RowCell>
              <Table.RowCell>
                {expiresAt ? formatCreditExpiry(expiresAt) : 'Never'}
              </Table.RowCell>
              <Table.RowCell justify="end">
                {expiresAt ? (
                  <Button
                    size="xs"
                    variant="danger"
                    disabled={!canRemove}
                    tooltipProps={{
                      title: canRemove
                        ? undefined
                        : 'Requires billing admin permissions.',
                    }}
                    onClick={() =>
                      openRemoveCreditModal({
                        orgId,
                        amountCents,
                        expiresAt,
                        onSuccess: onRemoved,
                      })
                    }
                  >
                    Remove
                  </Button>
                ) : null}
              </Table.RowCell>
            </Table.Row>
          ))
        )}
      </CreditsTable>
    </Panel>
  );
}

const CreditsTable = styled(Table)`
  border: none;
  border-radius: 0 0 calc(${p => p.theme.radius.md} - 1px)
    calc(${p => p.theme.radius.md} - 1px);
`;
