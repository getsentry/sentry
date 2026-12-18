import type {Scope} from 'sentry/constants/scopes';

import type {TimeseriesValue} from './core';
import type {SDKUpdatesSuggestion} from './event';
import type {Organization, Team} from './organization';
import type {PlatformKey} from './platform';
import type {Deploy} from './release';
import type {DynamicSamplingBias} from './sampling';

// Minimal project representation for use with avatars.
export type AvatarProject = {slug: string; id?: string | number; platform?: PlatformKey};

export type ProjectStats = TimeseriesValue[];

/**
 * Matches the response from `ProjectSummarySerializer` used by
 * `GET /organizations/{org}/projects/`.
 *
 * This is what `ProjectsStore`, `useProjects`, and the bootstrap requests hold.
 * Optional fields like `stats`, `transactionStats`, and `sessionStats` are only
 * present when the corresponding query params (`statsPeriod`, etc.) are passed.
 * `latestDeploys` is excluded when `collapse=latestDeploys` is sent.
 */
interface ProjectSummary extends AvatarProject {
  access: Scope[];
  dateCreated: string;
  environments: string[];
  features: string[];
  firstEvent: string | null;
  firstTransactionEvent: boolean;
  hasAccess: boolean;
  hasFeedbacks: boolean;
  hasFlags: boolean;
  hasInsightsAgentMonitoring: boolean;
  hasInsightsAppStart: boolean;
  hasInsightsAssets: boolean;
  hasInsightsCaches: boolean;
  hasInsightsDb: boolean;
  hasInsightsHttp: boolean;
  hasInsightsMCP: boolean;
  hasInsightsQueues: boolean;
  hasInsightsScreenLoad: boolean;
  hasInsightsVitals: boolean;
  hasLogs: boolean;
  hasMinifiedStackTrace: boolean;
  hasMonitors: boolean;
  hasNewFeedbacks: boolean;
  hasProfiles: boolean;
  hasReplays: boolean;
  hasSessions: boolean;
  hasTraceMetrics: boolean;
  id: string;
  isBookmarked: boolean;
  isMember: boolean;
  name: string;
  platforms: PlatformKey[];
  team: Team;
  teams: Team[];
  hasUserReports?: boolean;
  latestDeploys?: Record<string, Pick<Deploy, 'dateFinished' | 'version'>> | null;
  latestRelease?: {version: string} | null;
  organization?: Pick<Organization, 'id' | 'slug'>;
  sessionStats?: {
    currentCrashFreeRate: number | null;
    hasHealthData: boolean;
    previousCrashFreeRate: number | null;
  };
  stats?: ProjectStats;
  transactionStats?: ProjectStats;
}

/**
 * Matches `ProjectSummarySerializer` when callers request project option
 * expansion from `GET /organizations/{org}/projects/` using one or more
 * `options` query params.
 *
 * The `options` field is omitted unless requested and may still be empty when
 * none of the requested options have been set for the project.
 */
export interface ProjectSummaryWithOptions extends ProjectSummary {
  options?: Record<string, unknown>;
}

/**
 * Matches the response from `DetailedProjectSerializer` used by
 * `GET /projects/{org}/{project}/`.
 *
 * The `organization` field can be collapsed to `{id, slug}` with
 * `collapse=organization`.
 */
export interface DetailedProject extends ProjectSummary {
  allowedDomains: string[];
  dataScrubber: boolean;
  dataScrubberDefaults: boolean;
  derivedGroupingEnhancements: string;
  digestsMaxDelay: number;
  digestsMinDelay: number;
  dynamicSamplingBiases: DynamicSamplingBias[] | null;
  enableAutoReleaseCreation: boolean;
  fingerprintingRules: string;
  groupingConfig: string;
  groupingEnhancements: string;
  isInternal: boolean;
  organization: Pick<Organization, 'id' | 'slug'>;
  processingIssues: number;
  relayPiiConfig: string;
  resolveAge: number;
  safeFields: string[];
  scrapeJavaScript: boolean;
  scrubIPAddresses: boolean;
  sensitiveFields: string[];
  storeCrashReports: number | null;
  subjectTemplate: string;
  verifySSL: boolean;
  attachmentsRole?: string | null;
  autofixAutomationTuning?: 'off' | 'super_low' | 'low' | 'medium' | 'high' | 'always';
  builtinSymbolSources?: string[];
  debugFilesRole?: string | null;
  defaultEnvironment?: string;
  enableNativeSourceServerMapping?: boolean;
  highlightContext?: Record<string, string[]>;
  highlightPreset?: {context: Record<string, string[]>; tags: string[]};
  highlightTags?: string[];
  impactAssessmentProjectContext?: string | null;
  options?: Record<string, boolean | string>;
  preprodDistributionEnabledByCustomer?: boolean;
  preprodDistributionEnabledQuery?: string | null;
  preprodDistributionPrCommentsEnabledByCustomer?: boolean;
  preprodSizeEnabledByCustomer?: boolean;
  preprodSizeEnabledQuery?: string | null;
  preprodSizePrCommentsEnabled?: boolean;
  preprodSizePrCommentsRules?: unknown[];
  preprodSizeStatusChecksEnabled?: boolean;
  preprodSizeStatusChecksRules?: unknown[];
  preprodSnapshotPrCommentsEnabled?: boolean;
  preprodSnapshotPrCommentsPostOnAdded?: boolean;
  preprodSnapshotPrCommentsPostOnChanged?: boolean;
  preprodSnapshotPrCommentsPostOnRemoved?: boolean;
  preprodSnapshotPrCommentsPostOnRenamed?: boolean;
  preprodSnapshotStatusChecksEnabled?: boolean;
  preprodSnapshotStatusChecksFailOnAdded?: boolean;
  preprodSnapshotStatusChecksFailOnChanged?: boolean;
  preprodSnapshotStatusChecksFailOnRemoved?: boolean;
  preprodSnapshotStatusChecksFailOnRenamed?: boolean;
  scmSourceContextEnabled?: boolean;
  securityToken?: string;
  securityTokenHeader?: string;
  seerScannerAutomation?: boolean;
  subjectPrefix?: string;
  symbolSources?: string;
  tempestFetchScreenshots?: boolean;
}

export type Project = ProjectSummary;

export type MinimalProject = Pick<ProjectSummary, 'id' | 'slug' | 'platform'>;

// Response from project_keys endpoints.
export type ProjectKey = {
  browserSdk: {choices: Array<[key: string, value: string]>};
  browserSdkVersion: ProjectKey['browserSdk']['choices'][number][0];
  dateCreated: string;
  dsn: {
    cdn: string;
    crons: string;
    csp: string;
    integration: string;
    minidump: string;
    otlp_logs: string;
    otlp_traces: string;
    playstation: string;
    public: string;
    secret: string;
    security: string;
    unreal: string;
  };
  dynamicSdkLoaderOptions: {
    hasDebug: boolean;
    hasFeedback: boolean;
    hasLogsAndMetrics: boolean;
    hasPerformance: boolean;
    hasReplay: boolean;
  };
  id: string;
  isActive: boolean;
  label: string;
  name: string;
  projectId: number;
  public: string;
  rateLimit: {count: number; window: number} | null;
  secret: string;
  useCase?: string;
};

export type ProjectSdkUpdates = {
  projectId: string;
  sdkName: string;
  sdkVersion: string;
  suggestions: SDKUpdatesSuggestion[];
};

export type Environment = {displayName: string; id: string; name: string};

export interface TeamWithProjects extends Team {
  projects: Project[];
}

export type PlatformIntegration = {
  id: PlatformKey;
  language: string;
  link: string | null;
  name: string;
  type: string;
  deprecated?: boolean;
  /**
   * True for a platform that is still valid for existing projects but is no
   * longer offered when creating one. Its docs stay reachable, unlike
   * `deprecated`.
   */
  hidden?: boolean;
  iconConfig?: {withLanguageIcon: boolean};
};
