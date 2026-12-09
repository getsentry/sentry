import {Fragment, lazy, Suspense, useMemo} from 'react';
import {IconBroadcast} from '@sentry/icons/broadcast';
import {useQuery} from '@tanstack/react-query';

import {Flex, Stack} from '@sentry/scraps/layout';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import type {Broadcast} from 'sentry/types/system';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

import {PrimaryNavigation, usePrimaryNavigationButtonOverlay} from './components';

export const broadcastsApiOptions = (orgSlug: string) =>
  apiOptions.as<Broadcast[]>()('/organizations/$organizationIdOrSlug/broadcasts/', {
    path: {organizationIdOrSlug: orgSlug},
    query: {show: 'latest', limit: '3'},
    staleTime: 1000 * 60 * 5,
  });

/**
 * Recent broadcasts plus the derived unseen/deduped views of them. Shared by the
 * standalone What's New button and the help menu entry that replaces it when the
 * navigation row has no room for a dedicated trigger.
 */
export function useWhatsNewBroadcasts() {
  const organization = useOrganization();
  const {isPending, data: broadcasts} = useQuery({
    ...broadcastsApiOptions(organization.slug),
    refetchInterval: 1000 * 60 * 10,
    refetchOnWindowFocus: true,
  });
  const allBroadcasts = useMemo(
    () => (Array.isArray(broadcasts) ? broadcasts : []),
    [broadcasts]
  );

  const unseenPostIds = useMemo(
    () => allBroadcasts.filter(item => !item.hasSeen).map(item => item.id),
    [allBroadcasts]
  );

  const uniqueBroadcasts = useMemo(() => {
    const seenTitles = new Set<string>();
    return allBroadcasts.filter(item => {
      if (seenTitles.has(item.title)) {
        return false;
      }
      seenTitles.add(item.title);
      return true;
    });
  }, [allBroadcasts]);

  return {isPending, unseenPostIds, uniqueBroadcasts};
}

export function WhatsNewSkeleton() {
  return (
    <Stack overscrollBehavior="contain" gap="xl">
      {[1, 2, 3].map(item => (
        <Stack key={item} gap="md">
          <Flex align="center" justify="between" flex={1}>
            <Placeholder height="24px" width="64%" />
            <Placeholder height="24px" width="30%" />
          </Flex>
          <Placeholder height="124px" width="100%" />

          {item < 3 && <Stack.Separator borderColor="secondary" />}
        </Stack>
      ))}
    </Stack>
  );
}

const WhatsNewBroadcasts = lazy(() =>
  import('./whatsNewContent').then(m => ({default: m.WhatsNewBroadcasts}))
);

export function WhatsNewContent() {
  return (
    <Suspense fallback={<WhatsNewSkeleton />}>
      <WhatsNewBroadcasts />
    </Suspense>
  );
}

export function PrimaryNavigationWhatsNew() {
  const {unseenPostIds} = useWhatsNewBroadcasts();

  const {
    isOpen,
    triggerProps: overlayTriggerProps,
    overlayProps,
  } = usePrimaryNavigationButtonOverlay();

  return (
    <Fragment>
      <PrimaryNavigation.Button
        analyticsKey="broadcasts"
        label={t("What's New")}
        indicator={unseenPostIds.length > 0 ? 'accent' : undefined}
        buttonProps={{...overlayTriggerProps, icon: <IconBroadcast />}}
      />
      {isOpen && (
        <PrimaryNavigation.ButtonOverlay overlayProps={overlayProps}>
          {/* A failed chunk shows an error in the overlay instead of removing the button. */}
          <ErrorBoundary mini>
            <WhatsNewContent />
          </ErrorBoundary>
        </PrimaryNavigation.ButtonOverlay>
      )}
    </Fragment>
  );
}
