import {IconAdd} from '@sentry/icons/add';
import {useMutation} from '@tanstack/react-query';

import {openConfirmModal} from '@sentry/scraps/confirm';
import {toast} from '@sentry/scraps/toast';

import {CMDKAction} from 'sentry/components/commandPalette/ui/cmdk';
import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';

interface OnboardingTestOrg {
  onboardingUrl: string;
  slug: string;
}

export function GsAdminCommandPaletteActions() {
  const {mutateAsync: createTestOrg} = useMutation({
    mutationFn: () =>
      fetchMutation<OnboardingTestOrg>({
        url: getApiUrl('/_admin/onboarding-test-org/'),
        method: 'POST',
      }),
  });

  // Errors are caught here instead of rejecting, so the confirm modal closes and
  // the server's message shows instead of the modal's generic one.
  async function createTestOrgAndOpenOnboarding() {
    try {
      const {onboardingUrl} = await createTestOrg();
      testableWindowLocation.assign(onboardingUrl);
    } catch (error) {
      toast.error(getRequestErrorUserMessage(error, t('Unable to create a test org.')));
    }
  }

  return (
    <CMDKAction
      display={{label: t('Test onboarding flow'), icon: <IconAdd />}}
      keywords={['onboarding', 'test org', 'sponsored']}
      onAction={() =>
        openConfirmModal({
          message: t(
            'Creates a new test organization on a sponsored Business plan, with you as the owner, and opens its onboarding.'
          ),
          confirmText: t('Create test org'),
          onConfirm: createTestOrgAndOpenOnboarding,
        })
      }
    />
  );
}
