export enum Tab {
  DETAILS = 'details',
  USER_FEEDBACK = 'user-feedback',
  ATTACHMENTS = 'attachments',
  EVENTS = 'events',
  REPLAYS = 'Replays',
  OPEN_PERIODS = 'open-periods',
  CHECK_INS = 'check-ins',
  UPTIME_CHECKS = 'uptime-checks',
  AUTOFIX = 'autofix',
}

export const TabPaths: Record<Tab, string> = {
  [Tab.DETAILS]: '',
  [Tab.USER_FEEDBACK]: 'feedback/',
  [Tab.ATTACHMENTS]: 'attachments/',
  [Tab.EVENTS]: 'events/',
  [Tab.REPLAYS]: 'replays/',
  [Tab.OPEN_PERIODS]: 'open-periods/',
  [Tab.CHECK_INS]: 'check-ins/',
  [Tab.UPTIME_CHECKS]: 'uptime-checks/',
  [Tab.AUTOFIX]: 'autofix/',
};

/**
 * Drawers on issue details, opened with the `drawer` query param so they can
 * sit on top of whichever tab is open.
 */
export enum IssueDrawer {
  ACTIVITY = 'activity',
  DISTRIBUTIONS = 'distributions', // Tags and feature flags
  MERGED = 'merged',
  SIMILAR_ISSUES = 'similar',
}

/**
 * Drawers used to be routes. These paths redirect to the `drawer` query param.
 */
export const LegacyIssueDrawerPaths: Record<IssueDrawer, string> = {
  [IssueDrawer.ACTIVITY]: 'activity/',
  [IssueDrawer.DISTRIBUTIONS]: 'distributions/',
  [IssueDrawer.MERGED]: 'merged/',
  [IssueDrawer.SIMILAR_ISSUES]: 'similar/',
};
