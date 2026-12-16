/* global process */

import {t} from 'sentry/locale';
import type {DataCategoryInfo} from 'sentry/types/dataCategory';
import {DataCategory, DataCategoryExact} from 'sentry/types/dataCategory';
import type {PermissionResource} from 'sentry/types/permissions';
import type {OrgRole} from 'sentry/types/roles';

import type {Scope} from './scopes';

export {API_ACCESS_SCOPES, ALLOWED_SCOPES} from 'sentry/constants/scopes';

/**
 * Common constants here
 */

// This is the element id where we render our React application to
export const ROOT_ELEMENT = 'blk_router';

export const USING_CUSTOMER_DOMAIN =
  typeof window === 'undefined' ? false : Boolean(window?.__initialData?.customerDomain);

export const CUSTOMER_DOMAIN =
  typeof window === 'undefined'
    ? undefined
    : window?.__initialData?.customerDomain?.subdomain;

// Constant used for tracking referrer in session storage rather than
// ?referrer=foo get parameter:
export const CUSTOM_REFERRER_KEY = 'customReferrer';

// This is considered the "default" route/view that users should be taken
// to when the application does not have any further context
//
// e.g. loading app root or switching organization
export const DEFAULT_APP_ROUTE = USING_CUSTOMER_DOMAIN
  ? '/issues/'
  : '/organizations/:orgSlug/issues/';

// These should only be used in the case where we cannot obtain roles through
// the members endpoint (primarily in cases where a user is admining a
// different organization they are not a OrganizationMember of ).
export const ORG_ROLES: OrgRole[] = [
  {
    id: 'member',
    name: 'Member',
    isAllowed: true,
    desc: 'Members can view and act on events, as well as view most other data within the organization.',
    minimumTeamRole: 'contributor',
    isTeamRolesAllowed: true,
  },
  {
    id: 'admin',
    name: 'Admin',
    isAllowed: true,
    desc: "Admin privileges on any teams of which they're a member. They can create new teams and projects, as well as remove teams and projects on which they already hold membership (or all teams, if open membership is enabled). Additionally, they can manage memberships of teams that they are members of. They cannot invite members to the organization.",
    minimumTeamRole: 'admin',
    isTeamRolesAllowed: true,
  },
  {
    id: 'manager',
    name: 'Manager',
    isAllowed: true,
    desc: 'Gains admin access on all teams as well as the ability to add and remove members.',
    minimumTeamRole: 'admin',
    isTeamRolesAllowed: true,
  },
  {
    id: 'owner',
    name: 'Organization Owner',
    isAllowed: true,
    desc: 'Unrestricted access to the organization, its data, and its settings. Can add, modify, and delete projects and members, as well as make billing and plan changes.',
    minimumTeamRole: 'admin',
    isTeamRolesAllowed: true,
  },
];

type PermissionChoice = {
  label: 'No Access' | 'Read' | 'Read & Write' | 'Admin';
  scopes: Scope[];
};

export type PermissionObj = {
  choices: {
    'no-access': PermissionChoice;
    admin?: PermissionChoice;
    read?: PermissionChoice;
    write?: PermissionChoice;
  };
  help: string;
  resource: PermissionResource;
  label?: string;
};

export type SpecialPermissionObj = {
  fieldName: string;
  help: string;
  label: string;
  scope: Scope;
  summary: string;
};

export const RELEASE_ADOPTION_STAGES = ['low_adoption', 'adopted', 'replaced'];

export const DISTRIBUTION_SENTRY_APP_PERMISSION: PermissionObj = {
  resource: 'Distribution',
  help: 'Pre-release app distribution for trusted testers.',
  choices: {
    'no-access': {label: 'No Access', scopes: []},
    read: {label: 'Read', scopes: ['project:distribution']},
  },
};

// Only offered on personal tokens. The backend doesn't make
// `service_account:write` imply read, so Read & Write requests both.
export const SERVICE_ACCOUNT_SENTRY_APP_PERMISSION: PermissionObj = {
  resource: 'ServiceAccount',
  label: 'Service Accounts',
  help: 'Service accounts and their tokens',
  choices: {
    'no-access': {label: 'No Access', scopes: []},
    read: {label: 'Read', scopes: ['service_account:read']},
    write: {
      label: 'Read & Write',
      scopes: ['service_account:read', 'service_account:write'],
    },
  },
};

// Only offered on personal tokens. The backend doesn't make
// `attachment:write` imply read, so Read & Write requests both. A token's
// attachment scopes only work where the user's role meets the organization's
// Attachments Access setting.
export const ATTACHMENT_SENTRY_APP_PERMISSION: PermissionObj = {
  resource: 'Attachment',
  label: 'Attachments',
  help: 'Event and profile attachments, such as minidumps and screenshots',
  choices: {
    'no-access': {label: 'No Access', scopes: []},
    read: {label: 'Read', scopes: ['attachment:read']},
    write: {label: 'Read & Write', scopes: ['attachment:read', 'attachment:write']},
  },
};

// Only offered on personal tokens: it covers state Sentry keeps about the
// token's user, which integrations and service accounts don't have. The
// backend doesn't make `user_preference:write` imply read, so Read & Write
// requests both.
export const USER_PREFERENCE_SENTRY_APP_PERMISSION: PermissionObj = {
  resource: 'UserPreference',
  label: 'User Preferences',
  help: "Your recent searches, and the dashboards, saved queries, issue views, and transactions you've starred",
  choices: {
    'no-access': {label: 'No Access', scopes: []},
    read: {label: 'Read', scopes: ['user_preference:read']},
    write: {
      label: 'Read & Write',
      scopes: ['user_preference:read', 'user_preference:write'],
    },
  },
};

// Offered on personal tokens only for now. The backend doesn't let
// integrations request `saved_query` yet, and service accounts wait until the
// rest of the granular scopes land. The backend
// doesn't make `saved_query:write` imply read, so Read & Write requests both.
export const SAVED_QUERY_SENTRY_APP_PERMISSION: PermissionObj = {
  resource: 'SavedQuery',
  label: 'Saved Queries',
  help: 'Saved Explore Queries and Issue Views',
  choices: {
    'no-access': {label: 'No Access', scopes: []},
    read: {label: 'Read', scopes: ['saved_query:read']},
    write: {label: 'Read & Write', scopes: ['saved_query:read', 'saved_query:write']},
  },
};

export const SEER_SENTRY_APP_PERMISSION: PermissionObj = {
  resource: 'Seer',
  help: 'Seer-generated work, such as running Autofix analysis',
  choices: {
    'no-access': {label: 'No Access', scopes: []},
    read: {label: 'Read', scopes: ['seer:read']},
    write: {label: 'Read & Write', scopes: ['seer:read', 'seer:write']},
  },
};

export const CONTINUOUS_INTEGRATION_SENTRY_APP_PERMISSION: SpecialPermissionObj = {
  fieldName: 'ContinuousIntegration--permission',
  label: 'Continuous Integration (CI)',
  help: 'Allows CI and deployment tools to upload source maps, create releases, and manage code mappings for this organization.',
  summary: 'Source map upload, release creation, and code mappings.',
  scope: 'org:ci',
};

export enum GranularPermissionLevel {
  READ = 'read',
  CREATE = 'create',
  WRITE = 'write',
  DELETE = 'delete',
  ADMIN = 'admin',
  RELEASES = 'releases',
  INVITE = 'invite',
  BILLING = 'billing',
}

export type GranularPermissionObj = {
  /**
   * Short description shown under the label.
   */
  help: string;
  /**
   * Row label. Also identifies the row, since a resource can have several rows.
   */
  label: string;
  /**
   * Access levels in ascending order. Selecting a level also grants every
   * level before it.
   */
  levels: GranularPermissionLevel[];
  /**
   * Scope prefix, e.g. `dashboard` for `dashboard:read`.
   */
  resource: string;
};

// Granular permissions replace SENTRY_APP_PERMISSIONS on personal tokens while
// `organizations:granular-permission-scopes-ui` is enabled. Scopes listed here
// that the backend hasn't registered yet are rejected when creating a token.
//
// `project_v2:distribution` is left out: personal tokens can't be used for
// Distribution (see DISPLAYED_PERMISSIONS in apiNewToken.tsx).
export const GRANULAR_SENTRY_APP_PERMISSIONS: GranularPermissionObj[] = [
  // Ordered by how often people need them, most important first.
  {
    resource: 'issue',
    label: t('Issues'),
    help: t('Issues and their workflow statuses'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.DELETE,
      GranularPermissionLevel.ADMIN,
    ],
  },
  {
    resource: 'monitors',
    label: t('Monitors'),
    help: t('Monitors and the alerts they trigger'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.DELETE,
    ],
  },
  {
    resource: 'dashboard',
    label: t('Dashboards'),
    help: t('Dashboards and their widgets'),
    levels: [GranularPermissionLevel.READ, GranularPermissionLevel.WRITE],
  },
  {
    resource: 'event',
    label: t('Events'),
    help: t('Events sent to your projects'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.ADMIN,
    ],
  },
  {
    resource: 'attachment',
    label: t('Attachments'),
    help: t('Event and profile attachments, such as minidumps and screenshots'),
    levels: [GranularPermissionLevel.READ, GranularPermissionLevel.WRITE],
  },
  {
    resource: 'project_v2',
    label: t('Projects'),
    help: t('Projects, tags, debug files, and feedback'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.CREATE,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.ADMIN,
    ],
  },
  // Not a level above admin, so it gets its own row.
  {
    resource: 'project_v2',
    label: t('Project Releases'),
    help: t('Releases, commits, and related files within projects'),
    levels: [GranularPermissionLevel.RELEASES],
  },
  {
    resource: 'team_v2',
    label: t('Teams'),
    help: t('Teams and team membership'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.DELETE,
      GranularPermissionLevel.ADMIN,
    ],
  },
  {
    resource: 'member',
    label: t('Members'),
    help: t('Organization members and their roles'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.ADMIN,
    ],
  },
  // Not a level above admin, so it gets its own row.
  {
    resource: 'member',
    label: t('Member Invites'),
    help: t('Invite new members to the organization'),
    levels: [GranularPermissionLevel.INVITE],
  },
  {
    resource: 'org_v2',
    label: t('Organization'),
    help: t('Organization details and settings'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.ADMIN,
    ],
  },
  // Not a level above admin, so it gets its own row.
  {
    resource: 'org_v2',
    label: t('Billing'),
    help: t('Subscription, usage, and billing details'),
    levels: [GranularPermissionLevel.BILLING],
  },
  {
    resource: 'issueview',
    label: t('Issue Views'),
    help: t('Saved views of the issue stream'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.DELETE,
      GranularPermissionLevel.ADMIN,
    ],
  },
  {
    resource: 'savedquery',
    label: t('Saved Queries'),
    help: t('Saved Discover and Explore queries'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.DELETE,
      GranularPermissionLevel.ADMIN,
    ],
  },
  {
    resource: 'telemetry',
    label: t('Telemetry'),
    help: t('Telemetry data such as spans, logs, and metrics'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.ADMIN,
    ],
  },
  {
    resource: 'user_preference',
    label: t('User Preferences'),
    help: t(
      "Your recent searches, and the dashboards, saved queries, issue views, and transactions you've starred"
    ),
    levels: [GranularPermissionLevel.READ, GranularPermissionLevel.WRITE],
  },
  {
    resource: 'inbox',
    label: t('Personal Inbox'),
    help: t('Your inbox items and activity'),
    levels: [GranularPermissionLevel.READ, GranularPermissionLevel.WRITE],
  },
  // CI and integrations
  {
    resource: 'releases',
    label: t('Releases'),
    help: t('Read, update, and delete releases, typically from CI'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.DELETE,
    ],
  },
  {
    resource: 'source_maps',
    label: t('Source Maps'),
    help: t('Upload and manage source maps'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.DELETE,
    ],
  },
  {
    resource: 'repositories',
    label: t('Repositories'),
    help: t('Connected code repositories'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.DELETE,
    ],
  },
  {
    resource: 'integration',
    label: t('Integrations'),
    help: t('Installed integrations and their configuration'),
    levels: [
      GranularPermissionLevel.READ,
      GranularPermissionLevel.WRITE,
      GranularPermissionLevel.DELETE,
    ],
  },
];

export const SPECIAL_SENTRY_APP_PERMISSIONS: SpecialPermissionObj[] = [
  CONTINUOUS_INTEGRATION_SENTRY_APP_PERMISSION,
];

// We expose permissions for Sentry Apps in a more resource-centric way.
// All of the API_ACCESS_SCOPES from above should be represented in a more
// User-friendly way here.
export const SENTRY_APP_PERMISSIONS: PermissionObj[] = [
  {
    resource: 'Project',
    help: 'Projects, Tags, Debug Files, and Feedback',
    choices: {
      'no-access': {label: 'No Access', scopes: []},
      read: {label: 'Read', scopes: ['project:read']},
      write: {label: 'Read & Write', scopes: ['project:read', 'project:write']},
      admin: {label: 'Admin', scopes: ['project:read', 'project:write', 'project:admin']},
    },
  },
  {
    resource: 'Team',
    help: 'Teams of members',
    choices: {
      'no-access': {label: 'No Access', scopes: []},
      read: {label: 'Read', scopes: ['team:read']},
      write: {label: 'Read & Write', scopes: ['team:read', 'team:write']},
      admin: {label: 'Admin', scopes: ['team:read', 'team:write', 'team:admin']},
    },
  },
  {
    resource: 'Release',
    help: 'Releases, Commits, and related Files',
    choices: {
      'no-access': {label: 'No Access', scopes: []},
      admin: {label: 'Admin', scopes: ['project:releases']},
    },
  },
  DISTRIBUTION_SENTRY_APP_PERMISSION,
  {
    resource: 'Event',
    label: 'Issue & Event',
    help: 'Issues, Events, and workflow statuses',
    choices: {
      'no-access': {label: 'No Access', scopes: []},
      read: {label: 'Read', scopes: ['event:read']},
      write: {label: 'Read & Write', scopes: ['event:read', 'event:write']},
      admin: {label: 'Admin', scopes: ['event:read', 'event:write', 'event:admin']},
    },
  },
  {
    resource: 'Organization',
    help: 'Manage Organizations, resolve IDs, retrieve Repositories and Commits',
    choices: {
      'no-access': {label: 'No Access', scopes: []},
      read: {label: 'Read', scopes: ['org:read']},
      write: {label: 'Read & Write', scopes: ['org:read', 'org:write']},
      admin: {
        label: 'Admin',
        scopes: ['org:read', 'org:write', 'org:admin', 'org:integrations'],
      },
    },
  },
  {
    resource: 'Member',
    help: 'Manage Members within Teams',
    choices: {
      'no-access': {label: 'No Access', scopes: []},
      read: {label: 'Read', scopes: ['member:read']},
      write: {label: 'Read & Write', scopes: ['member:read', 'member:write']},
      admin: {label: 'Admin', scopes: ['member:read', 'member:write', 'member:admin']},
    },
  },
  {
    resource: 'Alerts',
    help: 'Manage Alerts',
    choices: {
      'no-access': {label: 'No Access', scopes: []},
      read: {label: 'Read', scopes: ['alerts:read']},
      write: {label: 'Read & Write', scopes: ['alerts:read', 'alerts:write']},
    },
  },
];

export const DEFAULT_DEBOUNCE_DURATION = 300;

// sentry.io project ID for seer-agents.
export const SEER_AGENTS_PROJECT_ID = 6178942;

export const MAX_PICKABLE_DAYS = 90;

export const DEFAULT_STATS_PERIOD = '14d';

export const TAXONOMY_DEFAULT_QUERY = 'is:unresolved';

export const DEFAULT_RELATIVE_PERIODS = {
  '1h': t('Last hour'),
  '24h': t('Last 24 hours'),
  '7d': t('Last 7 days'),
  '14d': t('Last 14 days'),
  '30d': t('Last 30 days'),
  '90d': t('Last 90 days'),
};

const DEFAULT_STATS_INFO = {
  showExternalStats: false,
  showInternalStats: true,
  yAxisMinInterval: 10,
};
const GIGABYTE = 10 ** 9;
const KILOBYTE = 10 ** 3;
const MILLISECONDS_IN_HOUR = 3_600_000;

/**
 * Default formatting configuration for count-based categories.
 * Most categories use this configuration.
 */
const DEFAULT_COUNT_FORMATTING = {
  unitType: 'count' as const,
  reservedMultiplier: 1,
  bigNumUnit: 0 as const,
  priceFormatting: {minFractionDigits: 5, maxFractionDigits: 7},
  projectedAbbreviated: true,
};

/**
 * Formatting configuration for byte-based categories (attachments, logs).
 * Reserved values are in GB, raw values are in bytes.
 */
const BYTES_FORMATTING = {
  unitType: 'bytes' as const,
  reservedMultiplier: GIGABYTE,
  bigNumUnit: 1 as const,
  priceFormatting: {minFractionDigits: 2, maxFractionDigits: 2},
  projectedAbbreviated: true,
};

/**
 * Formatting configuration for duration-based categories (continuous profiling).
 * Reserved values are in hours, raw values are in milliseconds.
 */
const DURATION_HOURS_FORMATTING = {
  unitType: 'durationHours' as const,
  reservedMultiplier: MILLISECONDS_IN_HOUR,
  bigNumUnit: 0 as const,
  priceFormatting: {minFractionDigits: 5, maxFractionDigits: 7},
  projectedAbbreviated: true,
};

// https://github.com/getsentry/relay/blob/master/relay-base-schema/src/data_category.rs
export const DATA_CATEGORY_INFO = {
  [DataCategoryExact.ERROR]: {
    name: DataCategoryExact.ERROR,
    plural: DataCategory.ERRORS,
    singular: 'error',
    displayName: 'error',
    titleName: t('Errors'),
    productName: t('Error Monitoring'),
    uid: 1,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/sentry-basics/',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.TRANSACTION]: {
    name: DataCategoryExact.TRANSACTION,
    plural: DataCategory.TRANSACTIONS,
    singular: 'transaction',
    displayName: 'transaction',
    titleName: t('Transactions'),
    productName: t('Performance Monitoring'),
    uid: 2,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/performance/',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.ATTACHMENT]: {
    name: DataCategoryExact.ATTACHMENT,
    plural: DataCategory.ATTACHMENTS,
    singular: 'attachment',
    displayName: 'attachment',
    titleName: t('Attachments'),
    productName: t('Attachments'),
    uid: 4,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/accounts/quotas/manage-attachments-quota/',
    statsInfo: {
      ...DEFAULT_STATS_INFO,
      showExternalStats: true,
      yAxisMinInterval: 0.5 * GIGABYTE,
    },
    formatting: {...BYTES_FORMATTING, projectedAbbreviated: false},
  },
  [DataCategoryExact.PROFILE]: {
    name: DataCategoryExact.PROFILE,
    plural: DataCategory.PROFILES,
    singular: 'profile',
    displayName: 'profile',
    titleName: t('Profiles'),
    productName: t('Continuous Profiling'),
    uid: 6,
    isBilledCategory: false,
    docsUrl: 'https://docs.sentry.io/product/profiling/',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.PROFILE_INDEXED]: {
    name: DataCategoryExact.PROFILE_INDEXED,
    plural: DataCategory.PROFILES_INDEXED,
    singular: 'profileIndexed',
    displayName: 'indexed profile',
    titleName: t('Indexed Profiles'),
    productName: t('Continuous Profiling'),
    uid: 11,
    isBilledCategory: false,
    statsInfo: DEFAULT_STATS_INFO,
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.REPLAY]: {
    name: DataCategoryExact.REPLAY,
    plural: DataCategory.REPLAYS,
    singular: 'replay',
    displayName: 'replay',
    titleName: t('Session Replays'),
    productName: t('Session Replay'),
    uid: 7,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/session-replay/',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.USER_REPORT_V2]: {
    name: DataCategoryExact.USER_REPORT_V2,
    plural: DataCategory.USER_REPORT_V2,
    singular: 'feedback',
    displayName: 'feedback',
    titleName: t('Feedback'),
    productName: t('Feedback'),
    uid: 14,
    isBilledCategory: false,
    docsUrl: 'https://docs.sentry.io/product/user-feedback/',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.TRANSACTION_PROCESSED]: {
    name: DataCategoryExact.TRANSACTION_PROCESSED,
    plural: DataCategory.TRANSACTIONS_PROCESSED,
    singular: 'transactionProcessed',
    displayName: 'transaction',
    titleName: t('Transactions'),
    productName: t('Performance Monitoring'),
    uid: 8,
    isBilledCategory: false,
    statsInfo: {...DEFAULT_STATS_INFO, showInternalStats: false},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.TRANSACTION_INDEXED]: {
    name: DataCategoryExact.TRANSACTION_INDEXED,
    plural: DataCategory.TRANSACTIONS_INDEXED,
    singular: 'transactionIndexed',
    displayName: 'indexed transaction',
    titleName: t('Indexed Transactions'),
    productName: t('Performance Monitoring'),
    uid: 9,
    isBilledCategory: false,
    statsInfo: DEFAULT_STATS_INFO,
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.MONITOR]: {
    name: DataCategoryExact.MONITOR,
    plural: DataCategory.MONITOR,
    singular: 'monitor',
    displayName: 'cron check-in',
    titleName: t('Cron Check-Ins'),
    productName: t('Cron Monitoring'),
    uid: 10,
    isBilledCategory: false,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.SPAN]: {
    name: DataCategoryExact.SPAN,
    plural: DataCategory.SPANS,
    singular: 'span',
    displayName: 'span',
    titleName: t('Spans'), // TODO(DS Spans): Update name
    productName: t('Tracing'),
    uid: 12,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/performance/',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.MONITOR_SEAT]: {
    name: DataCategoryExact.MONITOR_SEAT,
    plural: DataCategory.MONITOR_SEATS,
    singular: 'monitorSeat',
    displayName: 'cron monitor',
    titleName: t('Cron Monitors'),
    productName: t('Cron Monitoring'),
    uid: 13,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/crons/',
    statsInfo: {...DEFAULT_STATS_INFO, showInternalStats: false},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.SPAN_INDEXED]: {
    name: DataCategoryExact.SPAN_INDEXED,
    plural: DataCategory.SPANS_INDEXED,
    singular: 'spanIndexed',
    displayName: 'stored span',
    titleName: t('Stored Spans'),
    productName: t('Tracing'),
    uid: 16,
    isBilledCategory: false,
    docsUrl: 'https://docs.sentry.io/product/performance/',
    statsInfo: DEFAULT_STATS_INFO,
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.PROFILE_DURATION]: {
    name: DataCategoryExact.PROFILE_DURATION,
    plural: DataCategory.PROFILE_DURATION,
    singular: 'profileDuration',
    displayName: 'continuous profile hour',
    titleName: t('Continuous Profile Hours'),
    productName: t('Continuous Profiling'),
    uid: 17,
    isBilledCategory: true,
    docsUrl:
      'https://docs.sentry.io/product/profiling/getting-started/#continuous-profiling',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DURATION_HOURS_FORMATTING,
  },
  [DataCategoryExact.PROFILE_CHUNK]: {
    name: DataCategoryExact.PROFILE_CHUNK,
    plural: DataCategory.PROFILE_CHUNKS,
    singular: 'profileChunk',
    displayName: 'profile chunk',
    titleName: t('Profile Chunks'),
    productName: t('Continuous Profiling'),
    uid: 18,
    isBilledCategory: false,
    statsInfo: DEFAULT_STATS_INFO,
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.PROFILE_DURATION_UI]: {
    name: DataCategoryExact.PROFILE_DURATION_UI,
    plural: DataCategory.PROFILE_DURATION_UI,
    singular: 'profileDurationUI',
    displayName: 'UI profile hour',
    titleName: t('UI Profile Hours'),
    productName: t('UI Profiling'),
    uid: 25,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/profiling/getting-started/#ui-profiling',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DURATION_HOURS_FORMATTING,
  },
  [DataCategoryExact.PROFILE_CHUNK_UI]: {
    name: DataCategoryExact.PROFILE_CHUNK_UI,
    plural: DataCategory.PROFILE_CHUNKS_UI,
    singular: 'profileChunkUI',
    displayName: 'UI profile chunk',
    titleName: t('UI Profile Chunks'),
    productName: t('UI Profiling'),
    uid: 26,
    isBilledCategory: false,
    statsInfo: DEFAULT_STATS_INFO,
    formatting: DEFAULT_COUNT_FORMATTING,
  },

  [DataCategoryExact.UPTIME]: {
    name: DataCategoryExact.UPTIME,
    plural: DataCategory.UPTIME,
    singular: 'uptime',
    displayName: 'uptime monitor',
    titleName: t('Uptime Monitors'),
    productName: t('Uptime Monitoring'),
    uid: 21,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/alerts/uptime-monitoring/',
    statsInfo: {...DEFAULT_STATS_INFO, showInternalStats: false},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.LOG_ITEM]: {
    name: DataCategoryExact.LOG_ITEM,
    plural: DataCategory.LOG_ITEM,
    singular: 'logItem',
    displayName: 'log',
    titleName: t('Log Counts'), // Only currently visible internally, this name should change if we expose this to users.
    productName: t('Logging'),
    uid: 23,
    isBilledCategory: false,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.LOG_BYTE]: {
    name: DataCategoryExact.LOG_BYTE,
    plural: DataCategory.LOG_BYTE,
    singular: 'logByte',
    displayName: 'log byte',
    titleName: t('Logs'),
    productName: t('Logging'),
    uid: 24,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/logs/getting-started/',
    statsInfo: {
      ...DEFAULT_STATS_INFO,
      showExternalStats: true,
      yAxisMinInterval: 1 * KILOBYTE,
    },
    formatting: BYTES_FORMATTING,
  },
  [DataCategoryExact.SEER_AUTOFIX]: {
    name: DataCategoryExact.SEER_AUTOFIX,
    plural: DataCategory.SEER_AUTOFIX,
    singular: 'seerAutofix',
    displayName: 'issue fix',
    titleName: t('Issue Fixes'),
    productName: t('Seer'),
    uid: 27,
    isBilledCategory: true,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.SEER_SCANNER]: {
    name: DataCategoryExact.SEER_SCANNER,
    plural: DataCategory.SEER_SCANNER,
    singular: 'seerScanner',
    displayName: 'issue scan',
    titleName: t('Issue Scans'),
    productName: t('Seer'),
    uid: 28,
    isBilledCategory: true,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.TRACE_METRIC]: {
    name: DataCategoryExact.TRACE_METRIC,
    plural: DataCategory.TRACE_METRICS,
    singular: 'applicationMetric',
    displayName: 'application metric',
    titleName: t('Application Metric Counts'), // Only currently visible internally, this name should change if we expose this to users.
    productName: t('Application Metrics'),
    uid: 33,
    isBilledCategory: false,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.TRACE_METRIC_BYTE]: {
    name: DataCategoryExact.TRACE_METRIC_BYTE,
    plural: DataCategory.TRACE_METRIC_BYTE,
    singular: 'applicationMetricByte',
    displayName: 'application metric byte',
    titleName: t('Application Metrics'),
    productName: t('Application Metrics'),
    uid: 37,
    isBilledCategory: true,
    statsInfo: {
      ...DEFAULT_STATS_INFO,
      showExternalStats: true,
      yAxisMinInterval: 1 * KILOBYTE,
    },
    formatting: BYTES_FORMATTING,
  },
  [DataCategoryExact.SEER_USER]: {
    name: DataCategoryExact.SEER_USER,
    plural: DataCategory.SEER_USER,
    singular: 'seerUser',
    displayName: 'active contributor',
    titleName: t('Active Contributors'),
    productName: t('Seer'),
    uid: 34,
    isBilledCategory: true,
    statsInfo: {
      ...DEFAULT_STATS_INFO,
      showExternalStats: false, // TODO(seer): add external stats when ready
    },
    getProductLink: organization => `/settings/${organization.slug}/seer/`,
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.SIZE_ANALYSIS]: {
    name: DataCategoryExact.SIZE_ANALYSIS,
    plural: DataCategory.SIZE_ANALYSIS,
    singular: 'sizeAnalysis',
    displayName: 'size analysis build',
    titleName: t('Size Analysis Builds'),
    productName: t('Size Analysis Build'),
    uid: 35,
    isBilledCategory: true,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.INSTALLABLE_BUILD]: {
    name: DataCategoryExact.INSTALLABLE_BUILD,
    plural: DataCategory.INSTALLABLE_BUILD,
    singular: 'installableBuild',
    displayName: 'build distribution',
    titleName: t('Build Distributions'),
    productName: t('Build Distribution'),
    uid: 36,
    isBilledCategory: false,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
} as const satisfies Record<DataCategoryExact, DataCategoryInfo>;

// SmartSearchBar settings
export const MAX_AUTOCOMPLETE_RECENT_SEARCHES = 3;

export const DEFAULT_PER_PAGE = 50;

// Webpack configures DEPLOY_PREVIEW_CONFIG for deploy preview builds.
export const DEPLOY_PREVIEW_CONFIG = process.env.DEPLOY_PREVIEW_CONFIG as unknown as
  | undefined
  | false
  | {branch: string; commitSha: string; githubOrg: string; githubRepo: string};

// Webpack configures EXPERIMENTAL_SPA.
export const EXPERIMENTAL_SPA = process.env.EXPERIMENTAL_SPA as unknown as
  | undefined
  | boolean;

// so we don't use filtered values in certain display contexts
// TODO(kmclb): once relay is doing the scrubbing, the masking value will be dynamic,
// so this will have to change
export const FILTER_MASK = '[Filtered]';

// Keep in sync with RESERVED_PROJECT_SLUGS in src/sentry/constants.py
export const RESERVED_PROJECT_SLUGS: ReadonlySet<string> = new Set([
  '$all',
  'api-keys',
  'audit-log',
  'auth',
  'members',
  'projects',
  'rate-limits',
  'repos',
  'settings',
  'teams',
  'billing',
  'payments',
  'legal',
  'subscription',
  'support',
  'integrations',
  'developer-settings',
  'usage',
]);

export const CONFIG_DOCS_URL = 'https://develop.sentry.dev/config/';
export const DISCOVER2_DOCS_URL = 'https://docs.sentry.io/product/discover-queries/';
export const SPAN_PROPS_DOCS_URL =
  'https://docs.sentry.io/concepts/search/searchable-properties/spans/';

export {IS_ACCEPTANCE_TEST, NODE_ENV} from './env';
export const USE_TANSTACK_DEVTOOL = process.env.USE_TANSTACK_DEVTOOL;
