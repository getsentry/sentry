import type {TraceItemAttributeType} from 'sentry/views/explore/utils/traceItemAttributeKeysOptions';

/**
 * Places outside of the settings navigation that open a settings page, as a link or a button.
 * - `org_menu`: "Settings" item in the organization avatar menu
 * - `org_menu_subscription`: "Subscription" item in the organization avatar menu
 * - `user_menu`: "Settings" item in the user avatar menu
 * - `project_page_filter`: settings icon on a project in the project page filter
 * - `project_details_menu`: "Project Settings" item on the project details page
 * - `project_card`: settings icon on a project card in the projects list
 * - `usage_stats`: "Project Settings" button on a project row in the usage stats table
 */
export type SettingsEntryPoint =
  | 'org_menu'
  | 'org_menu_subscription'
  | 'user_menu'
  | 'project_page_filter'
  | 'project_details_menu'
  | 'project_card'
  | 'usage_stats';

/**
 * Where a project was picked from in the organization avatar menu.
 * - `quick_access`: the "Project Settings" section
 * - `all_projects`: the "View All Projects" submenu
 */
type SettingsOrgMenuProjectSource = 'quick_access' | 'all_projects';

export type SettingsEventParameters = {
  'notification_settings.tuning_page_viewed': {notification_type: string};
  'notification_settings.updated_tuning_setting': {
    notification_type: string;
    tuning_field_type: string;
  };
  /**
   * A custom attribute's description, notes, or examples were saved from the
   * project settings attribute details page.
   */
  'settings.attribute_metadata.changed': {attribute_type: TraceItemAttributeType};
  /**
   * A link or button outside of the settings navigation was clicked and opened a
   * settings page. `entry_point` says where it was.
   */
  'settings.entry_point_clicked': {entry_point: SettingsEntryPoint};
  /**
   * A project was bookmarked or unbookmarked from the organization avatar menu.
   */
  'settings.org_menu.project_bookmark_toggled': {
    bookmarked: boolean;
    source: SettingsOrgMenuProjectSource;
  };
  /**
   * A project was clicked in the organization avatar menu, opening its
   * project settings.
   */
  'settings.org_menu.project_clicked': {source: SettingsOrgMenuProjectSource};
  /**
   * A different organization was picked in the organization selector at the
   * top of the organization settings sidebar.
   */
  'settings.organization_selector.changed': Record<string, unknown>;
  /**
   * A different project was picked in the project selector at the top of the
   * project settings sidebar.
   */
  'settings.project_selector.changed': Record<string, unknown>;
  'sidebar.item_clicked': {dest: string; project_id?: string; sidebar_item_id?: string};
};

type SettingsEventKey = keyof SettingsEventParameters;

export const settingsEventMap: Record<SettingsEventKey, string | null> = {
  'notification_settings.tuning_page_viewed': 'Notification Settings: Tuning Page Viewed',
  'notification_settings.updated_tuning_setting':
    'Notification Settings: Updated Tuning Setting',
  'settings.attribute_metadata.changed': 'Settings: Attribute Metadata Changed',
  'settings.entry_point_clicked': 'Settings: Entry Point Clicked',
  'settings.org_menu.project_bookmark_toggled':
    'Settings: Org Menu Project Bookmark Toggled',
  'settings.org_menu.project_clicked': 'Settings: Org Menu Project Clicked',
  'settings.organization_selector.changed':
    'Settings: Sidebar Organization Selector Changed',
  'settings.project_selector.changed': 'Settings: Sidebar Project Selector Changed',
  'sidebar.item_clicked': 'Sidebar: Item Clicked',
};
