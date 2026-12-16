export type Series = {
  dimensionValue: string;
  environment: string;
  metric: string;
  signal: string;
};

// A notebook snapshot survives the workflow that supplied the measurements.
export type Anomaly = {
  detectedAt: string | null;
  detectorId: string;
  environment: string;
  evidence: {
    actual: number | null;
    changeType: string | null;
    confidence: number | null;
    dimensionValue: string | null;
    expected: number | null;
    metric: string | null;
    signal: string | null;
    startedAt: string | null;
  };
  groupKey: string | null;
  investigationId: string;
  isOpen: boolean | null;
  projectId: string;
  urgency: string | null;
  seriesQuery?: Record<string, unknown> | null;
};

export type EpisodeOpen = {
  changeType: string;
  series: Series;
  startedAt: string;
  timestamp: string;
};

export type Evaluation = {
  displayEnd: string;
  displayStart: string;
  minutes: Array<{
    actual: number | null;
    episodeOpen: boolean;
    expected: number | null;
    flagged: boolean;
    lower: number | null;
    quorumCount: number;
    timestamp: string;
    upper: number | null;
    event?: string;
  }>;
  opens: EpisodeOpen[];
  quorumRequired: number | null;
  quorumWindow: number | null;
  replayedTo: string;
  series: Series;
  shapesAvailable: boolean;
};
