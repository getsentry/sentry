import {expectTypeOf} from 'expect-type';

import type {Group, Tag} from 'sentry/types/group';
import type {OrganizationIntegration, Repository} from 'sentry/types/integrations';
import type {
  DetailedTeam,
  Member,
  Organization,
  OrganizationSummary,
  Team,
} from 'sentry/types/organization';
import type {
  DetailedProject,
  Environment,
  Project,
  ProjectKey,
} from 'sentry/types/project';
import type {Release} from 'sentry/types/release';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import type {DashboardListItem} from 'sentry/views/dashboards/types';
import type {Monitor} from 'sentry/views/insights/crons/types';

import type {ContractApiUrl, ContractResponse} from './apiContracts';

/**
 * The response type `@sentry/api` declares for `GET <route>`.
 */
type Get<TRoute extends ContractApiUrl> = ContractResponse<TRoute>;

/**
 * The element type of a list response.
 */
type Item<T> = T extends Array<infer TItem> ? TItem : T;

/**
 * The keys of `TFrontend` that `TBackend` does not satisfy: required on the
 * frontend but absent from the published contract, or declared with an
 * incompatible type. Each key maps to the two sides' types (or a note that the
 * published contract lacks the key), so hovering a `Drift<...>` alias shows the
 * exact disagreement.
 */
type Drift<TBackend, TFrontend> = {
  [
    K in keyof TFrontend as K extends keyof TBackend
      ? TBackend[K] extends TFrontend[K]
        ? never
        : K
      : undefined extends TFrontend[K]
        ? never
        : K
  ]: K extends keyof TBackend
    ? {backend: TBackend[K]; frontend: TFrontend[K]}
    : 'missing from the published contract';
};

type OrganizationList = Drift<Item<Get<'/organizations/'>>, OrganizationSummary>;
type OrganizationDetails = Drift<
  Get<'/organizations/$organizationIdOrSlug/'>,
  Organization
>;
type OrganizationProjects = Drift<
  Item<Get<'/organizations/$organizationIdOrSlug/projects/'>>,
  Project
>;
type OrganizationTeams = Drift<
  Item<Get<'/organizations/$organizationIdOrSlug/teams/'>>,
  Team
>;
type OrganizationMembers = Drift<
  Item<Get<'/organizations/$organizationIdOrSlug/members/'>>,
  Member
>;
type OrganizationMemberDetails = Drift<
  Get<'/organizations/$organizationIdOrSlug/members/$memberId/'>,
  Member
>;
type OrganizationReleases = Drift<
  Item<Get<'/organizations/$organizationIdOrSlug/releases/'>>,
  Release
>;
type OrganizationEnvironments = Drift<
  Item<Get<'/organizations/$organizationIdOrSlug/environments/'>>,
  Environment
>;
type OrganizationRepositories = Drift<
  Item<Get<'/organizations/$organizationIdOrSlug/repos/'>>,
  Repository
>;
type OrganizationIntegrations = Drift<
  Item<Get<'/organizations/$organizationIdOrSlug/integrations/'>>,
  OrganizationIntegration
>;
type OrganizationDashboards = Drift<
  Item<Get<'/organizations/$organizationIdOrSlug/dashboards/'>>,
  DashboardListItem
>;
type OrganizationIssues = Drift<
  Item<Get<'/organizations/$organizationIdOrSlug/issues/'>>,
  Group
>;
type IssueDetails = Drift<
  Get<'/organizations/$organizationIdOrSlug/issues/$issueId/'>,
  Group
>;
type OrganizationMonitors = Drift<
  Item<Get<'/organizations/$organizationIdOrSlug/monitors/'>>,
  Monitor
>;
type OrganizationTags = Drift<
  Item<Get<'/organizations/$organizationIdOrSlug/tags/'>>,
  Tag
>;
type OrganizationDetectors = Drift<
  Item<Get<'/organizations/$organizationIdOrSlug/detectors/'>>,
  Detector
>;
type ProjectDetails = Drift<
  Get<'/projects/$organizationIdOrSlug/$projectIdOrSlug/'>,
  DetailedProject
>;
type ProjectKeys = Drift<
  Item<Get<'/projects/$organizationIdOrSlug/$projectIdOrSlug/keys/'>>,
  ProjectKey
>;
type ProjectEnvironments = Drift<
  Item<Get<'/projects/$organizationIdOrSlug/$projectIdOrSlug/environments/'>>,
  Environment
>;
type ProjectTeams = Drift<
  Item<Get<'/projects/$organizationIdOrSlug/$projectIdOrSlug/teams/'>>,
  Team
>;
type TeamDetails = Drift<
  Get<'/teams/$organizationIdOrSlug/$teamIdOrSlug/'>,
  DetailedTeam
>;
type TeamProjects = Drift<
  Item<Get<'/teams/$organizationIdOrSlug/$teamIdOrSlug/projects/'>>,
  Project
>;

/**
 * The published response contracts in `@sentry/api` should be assignable to the
 * hand-written frontend types that consume them. Each assertion lists the keys
 * allowed to drift today, so a new disagreement fails typecheck when the app
 * moves to a newer `@sentry/api`. A fix passes, so the bump that brings it needs
 * no frontend change; remove the fixed key from the list afterwards. The goal
 * is `never` everywhere.
 *
 * A drifting key means one of: the backend's declared response lacks a field
 * the serializer really sends, or marks it optional (declare it on the
 * backend), the backend declares a looser type than the frontend relies on
 * (`str` where the frontend expects a literal union, `dict[str, Any]` where it
 * expects a shape), or the frontend type claims something the API never
 * returns (fix the frontend type). Hover the `Drift<...>` alias for the two
 * sides of each key.
 */
describe('API contracts', () => {
  it('organization endpoints', () => {
    expectTypeOf<keyof OrganizationList>().toExtend<
      | 'avatar'
      | 'hideAiFeatures'
      | 'issueAlertsThreadFlag'
      | 'metricAlertsThreadFlag'
      | 'status'
    >();
    expectTypeOf<keyof OrganizationDetails>().toExtend<
      | 'access'
      | 'aggregatedDataConsent'
      | 'alertsMemberWrite'
      | 'allowJoinRequests'
      | 'allowSharedIssues'
      | 'attachmentsRole'
      | 'autoEnableCodeReview'
      | 'autoOpenPrs'
      | 'availableRoles'
      | 'avatar'
      | 'dataScrubber'
      | 'dataScrubberDefaults'
      | 'debugFilesRole'
      | 'defaultAutomatedRunStoppingPoint'
      | 'defaultCodeReviewTriggers'
      | 'defaultCodingAgent'
      | 'defaultCodingAgentIntegrationId'
      | 'defaultRole'
      | 'enhancedPrivacy'
      | 'eventsMemberAdmin'
      | 'features'
      | 'hasGranularReplayPermissions'
      | 'hideAiFeatures'
      | 'isDefault'
      | 'isDynamicallySampled'
      | 'issueAlertsThreadFlag'
      | 'metricAlertsThreadFlag'
      | 'onboardingTasks'
      | 'openMembership'
      | 'orgRoleList'
      | 'pendingAccessRequests'
      | 'quota'
      | 'relayPiiConfig'
      | 'replayAccessMembers'
      | 'requiresSso'
      | 'safeFields'
      | 'samplingMode'
      | 'scrapeJavaScript'
      | 'scrubIPAddresses'
      | 'sensitiveFields'
      | 'status'
      | 'storeCrashReports'
      | 'streamlineOnly'
      | 'targetSampleRate'
      | 'teamRoleList'
    >();
    expectTypeOf<keyof OrganizationProjects>().toExtend<
      | 'access'
      | 'latestDeploys'
      | 'platform'
      | 'platforms'
      | 'stats'
      | 'team'
      | 'teams'
      | 'transactionStats'
    >();
    expectTypeOf<keyof OrganizationTeams>().toExtend<
      'access' | 'avatar' | 'externalTeams' | 'flags'
    >();
    expectTypeOf<keyof OrganizationMembers>().toExtend<
      | 'inviteStatus'
      | 'isOnlyOwner'
      | 'orgRoleList'
      | 'projects'
      | 'role'
      | 'roleName'
      | 'roles'
      | 'teamRoleList'
      | 'teamRoles'
      | 'teams'
      | 'user'
    >();
    expectTypeOf<keyof OrganizationMemberDetails>().toExtend<
      | 'inviteStatus'
      | 'projects'
      | 'role'
      | 'roleName'
      | 'roles'
      | 'teamRoleList'
      | 'user'
    >();
    expectTypeOf<keyof OrganizationReleases>().toExtend<
      | 'adoptionStages'
      | 'authors'
      | 'currentProjectMeta'
      | 'dateCreated'
      | 'dateReleased'
      | 'fileCount'
      | 'firstEvent'
      | 'id'
      | 'lastCommit'
      | 'lastDeploy'
      | 'lastEvent'
      | 'projects'
      | 'ref'
      | 'status'
      | 'url'
      | 'userAgent'
      | 'versionInfo'
    >();
    expectTypeOf<keyof OrganizationEnvironments>().toExtend<'displayName'>();
    expectTypeOf<keyof OrganizationRepositories>().toExtend<
      'externalId' | 'externalSlug' | 'integrationId' | 'provider' | 'status' | 'url'
    >();
    expectTypeOf<keyof OrganizationIntegrations>().toExtend<
      'configData' | 'configOrganization' | 'missingFeatures'
    >();
    expectTypeOf<keyof OrganizationDashboards>().toExtend<
      | 'createdBy'
      | 'filters'
      | 'lastVisited'
      | 'permissions'
      | 'prebuiltId'
      | 'widgetDisplay'
      | 'widgetPreview'
    >();
    expectTypeOf<keyof OrganizationIssues>().toExtend<
      | 'activity'
      | 'annotations'
      | 'assignedTo'
      | 'count'
      | 'culprit'
      | 'derivedData'
      | 'filtered'
      | 'firstSeen'
      | 'hasSeen'
      | 'integrationIssues'
      | 'isBookmarked'
      | 'isPublic'
      | 'isSubscribed'
      | 'issueCategory'
      | 'issueType'
      | 'lastSeen'
      | 'level'
      | 'lifetime'
      | 'logger'
      | 'metadata'
      | 'numComments'
      | 'owners'
      | 'participants'
      | 'permalink'
      | 'platform'
      | 'priority'
      | 'priorityLockedAt'
      | 'project'
      | 'seenBy'
      | 'sessionCount'
      | 'shareId'
      | 'shortId'
      | 'stats'
      | 'status'
      | 'statusDetails'
      | 'subscriptionDetails'
      | 'substatus'
      | 'title'
      | 'type'
      | 'userCount'
      | 'userReportCount'
    >();
    expectTypeOf<keyof IssueDetails>().toExtend<
      | 'activity'
      | 'count'
      | 'culprit'
      | 'derivedData'
      | 'filtered'
      | 'firstSeen'
      | 'integrationIssues'
      | 'issueCategory'
      | 'issueType'
      | 'lastSeen'
      | 'level'
      | 'owners'
      | 'participants'
      | 'platform'
      | 'priority'
      | 'project'
      | 'seenBy'
      | 'shareId'
      | 'shortId'
      | 'stats'
      | 'status'
      | 'substatus'
      | 'type'
      | 'userCount'
    >();
    expectTypeOf<keyof OrganizationMonitors>().toExtend<
      'config' | 'environments' | 'owner' | 'project'
    >();
    expectTypeOf<keyof OrganizationTags>().toExtend<'totalValues' | 'uniqueValues'>();
    expectTypeOf<keyof OrganizationDetectors>().toExtend<
      | 'createdBy'
      | 'description'
      | 'lastTriggered'
      | 'latestGroup'
      | 'owner'
      | 'projectId'
      | 'type'
      | 'workflowIds'
    >();
  });

  it('project endpoints', () => {
    expectTypeOf<keyof ProjectDetails>().toExtend<
      | 'access'
      | 'autofixAutomationTuning'
      | 'defaultEnvironment'
      | 'dynamicSamplingBiases'
      | 'environments'
      | 'options'
      | 'platform'
      | 'platforms'
      | 'relayPiiConfig'
      | 'securityTokenHeader'
      | 'stats'
      | 'team'
      | 'teams'
      | 'transactionStats'
    >();
    expectTypeOf<keyof ProjectKeys>().toExtend<
      'browserSdk' | 'dateCreated' | 'public' | 'secret'
    >();
    expectTypeOf<keyof ProjectEnvironments>().toExtend<'displayName'>();
    expectTypeOf<keyof ProjectTeams>().toExtend<
      'access' | 'avatar' | 'externalTeams' | 'flags'
    >();
  });

  it('team endpoints', () => {
    expectTypeOf<keyof TeamDetails>().toExtend<
      'access' | 'avatar' | 'externalTeams' | 'flags' | 'projects'
    >();
    expectTypeOf<keyof TeamProjects>().toExtend<
      | 'access'
      | 'latestDeploys'
      | 'platform'
      | 'platforms'
      | 'stats'
      | 'team'
      | 'teams'
      | 'transactionStats'
    >();
  });
});
