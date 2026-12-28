import {useIsFetching, useIsMutating} from '@tanstack/react-query';

import {Flex} from '@sentry/scraps/layout';

import {makeOrganizationSeerSetupQueryKey} from 'sentry/components/events/autofix/useOrganizationSeerSetup';
import {setupCheckQueryKey} from 'sentry/components/events/autofix/useSeerAcknowledgeMutation';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {AskSeerLabel, AskSeerListItem} from './components';

export function AskSeerSetupLoading() {
  const organization = useOrganization();

  const isMutating = useIsMutating({
    mutationKey: [setupCheckQueryKey(organization.slug)],
  });

  const isPendingSetupCheck =
    useIsFetching({queryKey: makeOrganizationSeerSetupQueryKey(organization.slug)}) > 0;

  const loadingState = Boolean(isPendingSetupCheck || isMutating);

  if (loadingState) {
    return (
      <Flex
        area="seer"
        align="center"
        justify="start"
        width="100%"
        background="transparent.accent.muted"
        borderBottomColor="secondary"
      >
        <AskSeerListItem>
          <AskSeerLabel width="auto">{t('Loading Seer')}</AskSeerLabel>
          <LoadingIndicator size={16} style={{margin: 0}} />
        </AskSeerListItem>
      </Flex>
    );
  }

  return null;
}
