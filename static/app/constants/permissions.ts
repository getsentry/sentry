import {t} from 'sentry/locale';
import type {PermissionResource} from 'sentry/types/permissions';
import type {OrgRole} from 'sentry/types/roles';

import type {Scope} from './scopes';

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

export const DISTRIBUTION_SENTRY_APP_PERMISSION: PermissionObj = {
  resource: 'Distribution',
  help: 'Pre-release app distribution for trusted testers.',
  choices: {
    'no-access': {label: 'No Access', scopes: []},
    read: {label: 'Read', scopes: ['project:distribution']},
  },
};

// Only offered on personal tokens, for organizations with
// `organizations:service-accounts`. The backend doesn't make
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
