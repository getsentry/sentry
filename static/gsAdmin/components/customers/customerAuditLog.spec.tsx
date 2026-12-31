import {OrganizationFixture} from 'sentry-fixture/organization';

import {AdminAuditLogFixture} from 'getsentry-test/fixtures/adminAuditLog';
import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {CustomerAuditLog} from 'admin/components/customers/customerAuditLog';

describe('CustomerAuditLog', () => {
  const org = OrganizationFixture();

  function mockAuditLogsEndpoint(rows: Array<ReturnType<typeof AdminAuditLogFixture>>) {
    MockApiClient.addMockResponse({url: '/audit-logs/', body: {rows, filters: {}}});
  }

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('renders column headers', async () => {
    mockAuditLogsEndpoint([]);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    await waitFor(() => {
      expect(screen.getByText('Time')).toBeInTheDocument();
    });
    expect(screen.getByText('Action')).toBeInTheDocument();
    expect(screen.getByText('Staff')).toBeInTheDocument();
    expect(screen.getByText('Ticket')).toBeInTheDocument();
    expect(screen.getByText('Notes')).toBeInTheDocument();
  });

  it('renders a log entry with actor, event type, ticket, and notes', async () => {
    const entry = AdminAuditLogFixture({
      eventType: 'Plan Cancelled',
      actor: {email: 'staff@sentry.io', name: 'Staff User'},
      ticketId: 'https://sentry.zendesk.com/tickets/123',
      data: {notes: 'Cancelled per customer request'},
    });

    mockAuditLogsEndpoint([entry]);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    await waitFor(() => {
      expect(screen.getByText('Plan Cancelled')).toBeInTheDocument();
    });
    expect(screen.getByText('Staff User')).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'Staff User'})).toHaveAttribute(
      'href',
      'mailto:staff@sentry.io'
    );
    expect(screen.getByRole('link', {name: 'Ticket'})).toHaveAttribute(
      'href',
      'https://sentry.zendesk.com/tickets/123'
    );
    expect(screen.getByText('Cancelled per customer request')).toBeInTheDocument();
  });

  it('describes simulated LLM usage in the notes', async () => {
    const entry = AdminAuditLogFixture({
      eventType: 'Org: Simulate LLM usage',
      data: {
        notes: 'testing Seer invoicing',
        feature: 'test_paid',
        cost_usd: '12.5',
        project_id: '42',
        litellm_call_id: 'abc-123',
      },
    });

    mockAuditLogsEndpoint([entry]);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    expect(
      await screen.findByText(
        'Simulated $12.50 of test_paid usage in project 42 (call abc-123): testing Seer invoicing'
      )
    ).toBeInTheDocument();
  });

  it('shows the credit applied and the balance after it', async () => {
    const entry = AdminAuditLogFixture({
      eventType: 'Org: Apply or remove credit',
      data: {notes: 'Seer refund', balance_change: -1187, new_balance: -101187},
    });

    mockAuditLogsEndpoint([entry]);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    expect(
      await screen.findByText(
        'Applied $11.87 credit, balance now $1,011.87 credit: Seer refund'
      )
    ).toBeInTheDocument();
  });

  it('shows the credit removed and the balance after it', async () => {
    const entry = AdminAuditLogFixture({
      eventType: 'Org: Apply or remove credit',
      data: {balance_change: 500, new_balance: -1500},
    });

    mockAuditLogsEndpoint([entry]);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    expect(
      await screen.findByText('Removed $5.00 credit, balance now $15.00 credit')
    ).toBeInTheDocument();
  });

  it('shows when the credit expires', async () => {
    mockAuditLogsEndpoint([
      AdminAuditLogFixture({
        eventType: 'Org: Apply or remove credit',
        data: {balance_change: -500, new_balance: -1500, expires_at: '2027-03-01'},
      }),
    ]);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    expect(
      await screen.findByText(
        'Applied $5.00 credit expiring Mar 1, 2027, balance now $15.00 credit'
      )
    ).toBeInTheDocument();
  });

  it('shows only the notes of a credit entry written before amounts were stored', async () => {
    // Entries from May to September 2024 stored only these two fields.
    const entry = AdminAuditLogFixture({
      eventType: 'Org: Apply or remove credit',
      data: {notes: 'Seer refund', org_slug: 'org-slug'},
    });

    mockAuditLogsEndpoint([entry]);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    expect(await screen.findByText('Seer refund')).toBeInTheDocument();
    expect(screen.queryByText(/\$0\.00/)).not.toBeInTheDocument();
  });

  it('shows the amount of a ledger credit grant', async () => {
    const entry = AdminAuditLogFixture({
      eventType: 'Org: Grant ledger credit',
      data: {notes: 'goodwill', amount: 2500},
    });

    mockAuditLogsEndpoint([entry]);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    expect(
      await screen.findByText('Granted $25.00 credit: goodwill')
    ).toBeInTheDocument();
  });

  it('falls back to email when actor name is null', async () => {
    const entry = AdminAuditLogFixture({actor: {email: 'staff@sentry.io', name: null}});

    mockAuditLogsEndpoint([entry]);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    await waitFor(() => {
      expect(screen.getByRole('link', {name: 'staff@sentry.io'})).toHaveAttribute(
        'href',
        'mailto:staff@sentry.io'
      );
    });
  });

  it('renders em dash when actor is null', async () => {
    const entry = AdminAuditLogFixture({actor: null});

    mockAuditLogsEndpoint([entry]);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    await waitFor(() => {
      expect(screen.getAllByText('—').length).toBeGreaterThan(0);
    });
  });

  it('renders em dash when ticketId is null', async () => {
    const entry = AdminAuditLogFixture({ticketId: null});

    mockAuditLogsEndpoint([entry]);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    await waitFor(() => {
      expect(screen.queryByRole('link', {name: 'Ticket'})).not.toBeInTheDocument();
    });
  });

  it('renders em dash when notes are absent', async () => {
    const entry = AdminAuditLogFixture({data: {}});

    mockAuditLogsEndpoint([entry]);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    await waitFor(() => {
      expect(screen.getAllByText('—').length).toBeGreaterThan(0);
    });
  });

  it('renders multiple entries', async () => {
    const entries = [
      AdminAuditLogFixture({id: '1', eventType: 'Plan Cancelled'}),
      AdminAuditLogFixture({id: '2', eventType: 'Plan Changed'}),
    ];

    mockAuditLogsEndpoint(entries);

    render(<CustomerAuditLog orgSlug={org.slug} targetId={String(org.id)} />);

    await waitFor(() => {
      expect(screen.getByText('Plan Cancelled')).toBeInTheDocument();
    });
    expect(screen.getByText('Plan Changed')).toBeInTheDocument();
  });
});
