export type SpendAllocation = {
  billingMetric: string;
  consumedQuantity: number;
  costPerItem: number;
  reservedQuantity: number;
  targetId: number;
  targetSlug: string;
  targetType: string;
  // How much of the reserved volume can still be allocated. Older API responses leave it out.
  availableQuantity?: number;
};
