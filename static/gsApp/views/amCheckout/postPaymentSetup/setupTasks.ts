/**
 * The setup tasks in the order the page shows them. The first one that isn't
 * done gets the primary button.
 */
export const SETUP_TASK_ORDER = ['invite', 'messaging', 'code'] as const;

export type SetupTaskKey = (typeof SETUP_TASK_ORDER)[number];
