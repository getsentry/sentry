import {useEffect, useState} from 'react';
import {useLocation} from 'react-router';
import {useMutation} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {LoadingError} from 'sentry/components/loadingError';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {useUser} from 'sentry/utils/useUser';

import {OrganizationPicker} from './organizationPicker';
import {SignInAgainAlert} from './signInAgainAlert';
import {isRecentSignInRequired, isSudoCanceled} from './signInErrors';
import type {TokenOrganizationOption} from './types';
import {hasOrganizationDraft, useOrganizationSelection} from './useOrganizationSelection';
import {useSignInAgain} from './useSignInAgain';
import {useTokenOrganizationOptions} from './useTokenOrganizationOptions';

const MAX_SUMMARY_NAMES = 3;

interface OrganizationsEditorProps {
  /** Saves the organizations. The editor closes when it resolves. */
  onSave: (organizationIds: string[]) => Promise<unknown>;
  /** Null when it can access every organization of the user. */
  organizationIds: string[] | null;
  storageKey: string;
  onEditingChange?: (isEditing: boolean) => void;
  /** Called before the user leaves the page to sign in. */
  onLeave?: () => void;
}

/**
 * Shows the organizations that a token or an application can access, and lets the user change
 * them.
 */
export function OrganizationsEditor(props: OrganizationsEditorProps) {
  const {organizationIds, storageKey, onEditingChange} = props;
  const {options, isError, refetch} = useTokenOrganizationOptions({isEnabled: true});
  const user = useUser();
  const [isEditing, setIsEditing] = useState(() =>
    hasOrganizationDraft(storageKey, user.id)
  );

  // The form isn't there when its organizations fail to load, so the page keeps its own buttons.
  const isFormOpen = isEditing && !isError;
  useEffect(() => onEditingChange?.(isFormOpen), [isFormOpen, onEditingChange]);

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }
  if (!options) {
    return <Placeholder height="26px" />;
  }

  if (isEditing) {
    return (
      <OrganizationsForm
        {...props}
        options={options}
        onClose={() => setIsEditing(false)}
      />
    );
  }

  return (
    <Flex align="center" gap="lg">
      <Text size="sm">{getSummary(options, organizationIds)}</Text>
      <Button
        size="xs"
        onClick={() => setIsEditing(true)}
        aria-label={t('Edit organizations')}
      >
        {t('Edit')}
      </Button>
    </Flex>
  );
}

function OrganizationsForm({
  onClose,
  onLeave,
  onSave,
  options,
  organizationIds,
  storageKey,
}: OrganizationsEditorProps & {onClose: () => void; options: TokenOrganizationOption[]}) {
  const user = useUser();
  const {pathname, search} = useLocation();
  const selection = useOrganizationSelection({
    options,
    savedIds: organizationIds,
    storageKey,
    userId: user.id,
  });
  const signInAgain = useSignInAgain();

  const save = useMutation({
    mutationFn: onSave,
    onSuccess: () => {
      toast.success(t('Saved organizations'));
      onClose();
    },
    onError: error => {
      if (!isSudoCanceled(error) && !isRecentSignInRequired(error)) {
        toast.error(getRequestErrorUserMessage(error));
      }
    },
  });

  return (
    <Stack gap="md">
      <OrganizationPicker
        selection={selection}
        returnTo={`${pathname}${search}`}
        disabled={save.isPending}
        onLeave={onLeave}
      />
      {isRecentSignInRequired(save.error) && (
        <SignInAgainAlert
          busy={signInAgain.isPending}
          onSignIn={() => {
            selection.saveDraft();
            onLeave?.();
            signInAgain.mutate();
          }}
        />
      )}
      <Flex justify="end" gap="md">
        <Button size="xs" disabled={save.isPending} onClick={onClose}>
          {t('Cancel')}
        </Button>
        <Button
          size="xs"
          variant="primary"
          busy={save.isPending}
          onClick={() => save.mutate(selection.selectedIds)}
        >
          {t('Save')}
        </Button>
      </Flex>
    </Stack>
  );
}

function getSummary(
  options: TokenOrganizationOption[],
  organizationIds: string[] | null
) {
  if (organizationIds === null) {
    return t('All your organizations');
  }
  const names = options
    .filter(option => organizationIds.includes(option.id))
    .map(option => option.name);
  if (names.length === 0) {
    return t('No organizations');
  }
  const shown = names.slice(0, MAX_SUMMARY_NAMES).join(', ');
  const hiddenCount = names.length - MAX_SUMMARY_NAMES;
  return hiddenCount > 0 ? t('%s, and %s more', shown, hiddenCount) : shown;
}
