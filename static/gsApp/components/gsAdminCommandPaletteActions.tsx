import {IconAdd} from '@sentry/icons/add';
import {useIsMutating, useMutation} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {toast} from '@sentry/scraps/toast';

import {CMDKAction} from 'sentry/components/commandPalette/ui/cmdk';
import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';

const CREATE_TEST_ORG_MUTATION_KEY = ['create-test-org'];

interface TestOrg {
  onboardingUrl: string;
  slug: string;
}

// Creation can't be cancelled once it starts, so from then on the button only
// closes the dialog.
function DismissButton({onClick}: {onClick: () => void}) {
  const isCreating = useIsMutating({mutationKey: CREATE_TEST_ORG_MUTATION_KEY}) > 0;
  return <Button onClick={onClick}>{isCreating ? t('Close') : t('Cancel')}</Button>;
}

function offerOnboarding({slug, onboardingUrl}: TestOrg) {
  toast.success(t('Created test org %s.', slug), {
    action: {
      label: t('Open onboarding'),
      onClick: () => testableWindowLocation.assign(onboardingUrl),
    },
  });
}

export function GsAdminCommandPaletteActions() {
  const {mutateAsync: createTestOrg} = useMutation({
    mutationKey: CREATE_TEST_ORG_MUTATION_KEY,
    mutationFn: () =>
      fetchMutation<TestOrg>({url: getApiUrl('/_admin/test-orgs/'), method: 'POST'}),
  });

  function confirmAndCreateTestOrg() {
    let isDialogOpen = true;

    // Errors are caught here instead of rejecting, so the confirm modal closes and
    // the server's message shows instead of the modal's generic one.
    async function handleConfirm() {
      try {
        const testOrg = await createTestOrg();
        // Someone who closed the dialog has moved on, so they aren't redirected.
        if (isDialogOpen) {
          testableWindowLocation.assign(testOrg.onboardingUrl);
        } else {
          offerOnboarding(testOrg);
        }
      } catch (error) {
        toast.error(getRequestErrorUserMessage(error, t('Unable to create a test org.')));
      }
    }

    openConfirmModal({
      message: t(
        'Creates a new test organization on a sponsored Business plan, with you as the owner, and opens its onboarding.'
      ),
      confirmText: t('Create test org'),
      renderCancelButton: ({defaultOnClick}) => (
        <DismissButton onClick={defaultOnClick} />
      ),
      onConfirm: handleConfirm,
      onClose: () => {
        isDialogOpen = false;
      },
    });
  }

  return (
    <CMDKAction
      display={{label: t('Create test org'), icon: <IconAdd />}}
      keywords={['onboarding', 'sponsored']}
      onAction={confirmAndCreateTestOrg}
    />
  );
}
