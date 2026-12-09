import {DateTime} from '@sentry/scraps/dateTime';
import {Table} from '@sentry/scraps/table';

import {ResultGrid} from 'sentry/components/resultGrid';

import {displayPriceWithCents, formatBalance} from 'getsentry/utils/billing';

const SIMULATE_LLM_USAGE_EVENT = 'Org: Simulate LLM usage';
const BALANCE_CHANGE_EVENT = 'Org: Apply or remove credit';
const LEDGER_GRANT_EVENT = 'Org: Grant ledger credit';

type AuditEntry = {
  eventType: string;
  data?: {
    amount?: number;
    balance_change?: number;
    cost_usd?: string;
    feature?: string;
    litellm_call_id?: string;
    new_balance?: number;
    notes?: string;
    project_id?: string;
  };
};

function eventSummary(row: AuditEntry): string | null {
  const data = row.data ?? {};
  switch (row.eventType) {
    case SIMULATE_LLM_USAGE_EVENT:
      return `Simulated $${Number(data.cost_usd).toFixed(2)} of ${data.feature} usage in project ${data.project_id} (call ${data.litellm_call_id})`;
    case BALANCE_CHANGE_EVENT: {
      // A negative balance change is a credit for the organization.
      const balanceChange = data.balance_change ?? 0;
      const action = balanceChange < 0 ? 'Applied' : 'Removed';
      const amount = displayPriceWithCents({cents: Math.abs(balanceChange)});
      const change = `${action} ${amount} credit`;
      // Entries written before September 2024 have no new_balance.
      return data.new_balance === undefined
        ? change
        : `${change}, balance now ${formatBalance(data.new_balance)}`;
    }
    case LEDGER_GRANT_EVENT:
      return `Granted ${displayPriceWithCents({cents: data.amount ?? 0})} credit`;
    default:
      return null;
  }
}

function auditNote(row: AuditEntry): React.ReactNode {
  const notes = row.data?.notes;
  const summary = eventSummary(row);
  if (summary) {
    return notes ? `${summary}: ${notes}` : summary;
  }
  return notes ?? '—';
}

type Props = {orgSlug: string; targetId: string};

export function CustomerAuditLog({orgSlug, targetId}: Props) {
  return (
    <ResultGrid
      path=""
      endpoint="/audit-logs/"
      defaultParams={{target_id: targetId, org_slug: orgSlug, per_page: 100}}
      useQueryString={false}
      hasPagination={false}
      rowsFromData={(data: any) => data.rows}
      columns={[
        {key: 'timestamp', label: 'Time', width: 180},
        {key: 'event', label: 'Action'},
        {key: 'actor', label: 'Staff', width: 200},
        {key: 'ticket', label: 'Ticket', width: 200},
        {key: 'notes', label: 'Notes'},
      ]}
      columnsForRow={(row: any) => [
        <Table.RowCell key="timestamp">
          <DateTime date={row.timestamp} />
        </Table.RowCell>,
        <Table.RowCell key="event">{row.eventType}</Table.RowCell>,
        <Table.RowCell key="actor">
          {row.actor?.email ? (
            <a href={`mailto:${row.actor.email}`}>{row.actor.name ?? row.actor.email}</a>
          ) : (
            '—'
          )}
        </Table.RowCell>,
        <Table.RowCell key="ticket">
          {row.ticketId ? <a href={row.ticketId}>Ticket</a> : '—'}
        </Table.RowCell>,
        <Table.RowCell key="notes">{auditNote(row)}</Table.RowCell>,
      ]}
    />
  );
}
