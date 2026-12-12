export interface AnomalyEvidence {
  actual: number | null;
  changeType: string;
  confidence: number | null;
  dimensionValue: string | null;
  expected: number | null;
  metric: string;
  signal: string;
  startedAt: string;
}

export interface CurrentAnomaly {
  detectedAt: string;
  environment: string;
  evidence: AnomalyEvidence;
  groupKey: string;
  projectId: string;
  title: string;
  urgency: string;
}

export interface CurrentAnomaliesResponse {
  anomalies: CurrentAnomaly[];
  evaluatedTo: string | null;
}

export interface SeriesIdentity {
  dimensionValue: string;
  environment: string;
  metric: string;
  signal: string;
}

export interface EvaluationMinute {
  actual: number | null;
  episodeOpen: boolean;
  expected: number | null;
  flagged: boolean;
  lower: number | null;
  quorumCount: number;
  ratio: number | null;
  timestamp: string;
  upper: number | null;
  zscore: number | null;
  event?: string;
}

export interface EvaluationOpen {
  changeType: string;
  series: SeriesIdentity;
  startedAt: string;
  timestamp: string;
}

export interface EvaluationResponse {
  changeType: string | null;
  direction: string | null;
  displayStart: string;
  minChangeRatio: number;
  minutes: EvaluationMinute[];
  opens: EvaluationOpen[];
  quorumRequired: number | null;
  quorumWindow: number | null;
  replayedTo: string;
  series: SeriesIdentity;
  shapesAvailable: boolean;
  watched: boolean;
  zscoreThreshold: number;
}
