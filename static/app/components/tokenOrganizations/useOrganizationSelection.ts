import {useEffect, useState} from 'react';

import {
  readStorageValue,
  removeStorageValue,
  writeStorageValue,
} from 'sentry/utils/useSessionStorage';

import type {TokenOrganizationOption} from './types';

interface OrganizationSelectionDraft {
  selectedIds: string[];
  storageKey: string;
  userId: string;
}

interface OrganizationSelectionOptions {
  options: TokenOrganizationOption[];
  /** What the user chose before. Null when they haven't chosen yet. */
  savedIds: string[] | null;
  /** Identifies what the organizations are for, so that drafts don't mix. */
  storageKey: string;
  userId: string | undefined;
}

export interface OrganizationSelection {
  isSelectable: (option: TokenOrganizationOption) => boolean;
  onChange: (selectedIds: string[]) => void;
  options: TokenOrganizationOption[];
  /** Keep the organizations while the user leaves to sign in. */
  saveDraft: (organizationIds?: string[]) => void;
  selectedIds: string[];
  /** What the user selected here or before leaving. Undefined when they changed nothing. */
  wantedIds: string[] | undefined;
}

function getStorageKey(storageKey: string) {
  return `token-organizations:${storageKey}`;
}

function readDraft(storageKey: string) {
  return readStorageValue<OrganizationSelectionDraft | null>(
    getStorageKey(storageKey),
    null
  );
}

/** Whether the user left to sign in while choosing organizations, and is back. */
export function hasOrganizationDraft(storageKey: string, userId: string) {
  return readDraft(storageKey)?.userId === userId;
}

/**
 * Tracks the organizations the user selects. It survives leaving the page for an
 * organization's SSO.
 */
export function useOrganizationSelection({
  options,
  savedIds,
  storageKey,
  userId,
}: OrganizationSelectionOptions): OrganizationSelection {
  const key = getStorageKey(storageKey);
  const [selection, setSelection] = useState(() => readDraft(storageKey));

  // The draft is only for the return from signing in, not for later visits.
  useEffect(() => removeStorageValue(key), [key]);

  // An organization that was chosen before can stay without completing SSO again.
  const isSelectable = (option: TokenOrganizationOption) =>
    !option.ssoRequired || !!savedIds?.includes(option.id);

  const wantedIds =
    selection?.userId === userId && selection?.storageKey === storageKey
      ? selection.selectedIds
      : undefined;
  const initialIds = wantedIds ?? savedIds ?? options.map(option => option.id);
  const selectedIds = options
    .filter(option => initialIds.includes(option.id) && isSelectable(option))
    .map(option => option.id);

  return {
    options,
    isSelectable,
    selectedIds,
    wantedIds,
    onChange: ids => userId && setSelection({storageKey, userId, selectedIds: ids}),
    saveDraft: (organizationIds = selectedIds) => {
      if (!userId) {
        return;
      }
      const draft = {storageKey, userId, selectedIds: organizationIds};
      writeStorageValue(key, draft);
      // Signing in can also happen without leaving the page, which never reads the draft.
      setSelection(draft);
    },
  };
}
