export type AnomalyStatus = 'open' | 'resolved' | 'ruled_out';

export type AnomalyEvent = {
  actual: number | null;
  changeType: string;
  detectedAt: string;
  dimensionValue: string | null;
  environment: string;
  expected: number | null;
  groupKey: string;
  id: string;
  investigationId: string | null;
  metric: string;
  projectId: string;
  reason: string | null;
  resolvedAt: string | null;
  signal: string;
  startedAt: string;
  status: AnomalyStatus;
  title: string;
  urgency: 'low' | 'medium' | 'high' | null;
};
