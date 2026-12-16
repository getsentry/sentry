import {useMutation, useQueryClient} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {t, tn} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {updateInboxItemsMutationOptions} from './inboxApiOptions';

export function useInboxItemActions() {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {mutate, mutateAsync, isPending} = useMutation(
    updateInboxItemsMutationOptions({organization, queryClient})
  );

  const setArchived = async (ids: string[], isArchived: boolean) => {
    try {
      // The optimistic move unmounts the row before the request finishes.
      const {updatedCount} = await mutateAsync({target: ids, isArchived});
      if (!isArchived) {
        toast.success(tn('Restored %s item', 'Restored %s items', updatedCount));
        return;
      }

      toast.success(tn('Archived %s item', 'Archived %s items', updatedCount), {
        // A partial response doesn't identify which of the selected items moved.
        action:
          updatedCount === ids.length
            ? {label: t('Undo'), onClick: () => setArchived(ids, false)}
            : undefined,
      });
    } catch {
      toast.error(
        isArchived ? t('Unable to archive items') : t('Unable to restore items')
      );
    }
  };

  return {
    setArchived,
    updateInboxItems: mutate,
    updateInboxItemsAsync: mutateAsync,
    isPending,
  };
}
