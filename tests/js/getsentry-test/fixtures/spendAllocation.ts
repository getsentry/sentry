import type {SpendAllocation} from 'getsentry/views/spendAllocations/components/types';

const mockRootAllocations: SpendAllocation[] = [
  {
    billingMetric: 'error', // NOTE: db billingMetrics are singular and lowercase
    consumedQuantity: 0,
    costPerItem: 1,
    reservedQuantity: 100,
    targetId: 1,
    targetSlug: 'Orgfoo-errrs',
    targetType: 'Organization',
    shouldRecreate: true,
  },
  {
    billingMetric: 'transaction',
    consumedQuantity: 0,
    costPerItem: 1,
    reservedQuantity: 100,
    targetId: 2,
    targetSlug: 'Orgfoo-transactions',
    targetType: 'Organization',
    shouldRecreate: true,
  },
  {
    billingMetric: 'attachment',
    consumedQuantity: 0,
    costPerItem: 1,
    reservedQuantity: 100,
    targetId: 2,
    targetSlug: 'Orgfoo-attachments',
    targetType: 'Organization',
    shouldRecreate: true,
  },
];
const mockProjectAllocations: SpendAllocation[] = [
  {
    billingMetric: 'error',
    consumedQuantity: 0,
    costPerItem: 1,
    reservedQuantity: 100,
    targetId: 1,
    targetSlug: 'Projfoo-E1',
    targetType: 'Project',
    shouldRecreate: true,
  },
  {
    billingMetric: 'error',
    consumedQuantity: 0,
    costPerItem: 1,
    reservedQuantity: 50,
    targetId: 2,
    targetSlug: 'Projfoo-E2',
    targetType: 'Project',
    shouldRecreate: true,
  },
  {
    billingMetric: 'transaction',
    consumedQuantity: 0,
    costPerItem: 1,
    reservedQuantity: 10,
    targetId: 3,
    targetSlug: 'Projfoo-transaction',
    targetType: 'Project',
    shouldRecreate: true,
  },
];

const mockSpendAllocations = [...mockRootAllocations, ...mockProjectAllocations];

export {mockSpendAllocations, mockRootAllocations};
