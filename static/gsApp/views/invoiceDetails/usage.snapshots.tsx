import {
  InvoiceUsageNotAvailable,
  InvoiceUsagePeriod,
} from 'getsentry/views/invoiceDetails/usage';

const usage = {
  periodStart: '2026-10-01',
  periodEnd: '2026-10-31',
  categories: [
    {category: 'errors', label: 'Errors', usage: 62_000},
    {category: 'replays', label: 'Replays', usage: 1_180},
    {category: 'spans', label: 'Spans', usage: 5_800_000},
    {category: 'attachments', label: 'Attachments', usage: 620_000_000},
    {category: 'log_bytes', label: 'Logs', usage: 1_300_000_000},
  ],
};

describe('InvoiceUsagePeriod', () => {
  it.snapshot.each<number>([390, 1024])(
    'billed-usage',
    () => <InvoiceUsagePeriod usage={usage} />,
    width => ({viewport: width, tags: {area: 'billing'}})
  );
});

describe('InvoiceUsageNotAvailable', () => {
  it.snapshot.each<number>([390, 1024])(
    'usage-not-available-note',
    () => <InvoiceUsageNotAvailable />,
    width => ({viewport: width, tags: {area: 'billing'}})
  );
});
