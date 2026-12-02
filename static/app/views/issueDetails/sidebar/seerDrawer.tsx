import {useCallback} from 'react';

import type {Group} from 'sentry/types/group';
import {areAiFeaturesAllowed} from 'sentry/utils/seer/areAiFeaturesAllowed';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {makeSeerLocation} from 'sentry/views/issueDetails/autofix/utils';

/**
 * Autofix has its own tab, so every entry point that used to open the Seer
 * drawer navigates there instead. Legacy `?seerDrawer=true` URLs are redirected
 * by the issue details page and never reach here.
 */
export const useOpenSeerDrawer = ({group}: {group: Group}) => {
  const organization = useOrganization();
  const navigate = useNavigate();
  const location = useLocation();

  const openSeerDrawer = useCallback(() => {
    if (!areAiFeaturesAllowed(organization)) {
      return;
    }

    navigate(makeSeerLocation({organization, groupId: group.id, query: location.query}));
  }, [group.id, organization, navigate, location.query]);

  return {openSeerDrawer};
};
