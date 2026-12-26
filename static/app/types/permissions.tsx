export type PermissionValue = 'no-access' | 'read' | 'write' | 'admin';

export type Permissions = {
  Event: PermissionValue;
  Member: PermissionValue;
  Organization: PermissionValue;
  Project: PermissionValue;
  Release: PermissionValue;
  Team: PermissionValue;
  Alerts?: PermissionValue;
  Attachment?: PermissionValue;
  Distribution?: PermissionValue;
  Inbox?: PermissionValue;
  SavedQuery?: PermissionValue;
  Seer?: PermissionValue;
  ServiceAccount?: PermissionValue;
  UserPreference?: PermissionValue;
};

export type PermissionResource = keyof Permissions;
