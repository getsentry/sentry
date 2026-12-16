import {InvoiceUsagePeriod} from 'getsentry/views/invoiceDetails/usage';

const usage = {
  periodStart: '2026-10-01',
  periodEnd: '2026-10-31',
  categories: [
    {category: 'errors', label: 'Errors', usage: 62_000, free: 2_000},
    {category: 'replays', label: 'Replays', usage: 1_180, free: 0},
    {category: 'spans', label: 'Spans', usage: 5_800_000, free: 93_851},
    {category: 'attachments', label: 'Attachments', usage: 620_000_000, free: 0},
    {category: 'logBytes', label: 'Logs', usage: 1_300_000_000, free: 0},
  ],
};

describe('InvoiceUsagePeriod', () => {
  it.snapshot.each<number>([390, 1024])(
    'billed-usage',
    () => <InvoiceUsagePeriod usage={usage} />,
    width => ({viewport: width, tags: {area: 'billing'}})
  );
});
