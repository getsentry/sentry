import {Fragment, useEffect, useState} from 'react';
import {useMutation, useQueryClient} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {Image} from '@sentry/scraps/image';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import type {Broadcast} from 'sentry/types/system';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';

import {broadcastsApiOptions, useWhatsNewBroadcasts, WhatsNewSkeleton} from './whatsNew';

const BROADCAST_CATEGORIES: Record<NonNullable<Broadcast['category']>, string> = {
  announcement: t('Announcement'),
  feature: t('New Feature'),
  blog: t('Blog Post'),
  event: t('Event'),
  video: t('Video'),
  sdk_update: t('SDK Update'),
};

function BroadcastImage({src, alt}: {alt: string; src: string}) {
  const [loaded, setLoaded] = useState(false);

  return (
    <Fragment>
      {!loaded && <Placeholder width="100%" height="140px" />}
      <Image
        width="100%"
        src={src}
        alt={alt}
        radius="md"
        loading="eager"
        onLoad={() => setLoaded(true)}
        style={loaded ? undefined : {display: 'none'}}
      />
    </Fragment>
  );
}

function WhatsNewBroadcastList({
  unseenPostIds,
  isPending,
  broadcasts = [],
}: {
  broadcasts: Broadcast[] | undefined;
  isPending: boolean;
  unseenPostIds: string[];
}) {
  const api = useApi();
  const organization = useOrganization();
  const queryClient = useQueryClient();

  const {mutate: markBroadcastsAsSeen} = useMutation({
    mutationFn: (newUnseenPostIds: string[]) => {
      return api.requestPromise('/broadcasts/', {
        method: 'PUT',
        query: {id: newUnseenPostIds},
        data: {hasSeen: '1'},
      });
    },
    onSuccess: () => {
      queryClient.setQueryData(
        broadcastsApiOptions(organization.slug).queryKey,
        previous => ({
          json: Array.isArray(previous?.json)
            ? previous.json.map(item => ({...item, hasSeen: true}))
            : [],
          headers: previous?.headers ?? {},
        })
      );
    },
  });

  useEffect(() => {
    if (unseenPostIds.length === 0) {
      return;
    }

    const MARK_SEEN_DELAY = 2000;
    const markSeenTimeout = window.setTimeout(() => {
      markBroadcastsAsSeen(unseenPostIds);
    }, MARK_SEEN_DELAY);

    return () => {
      if (markSeenTimeout) {
        window.clearTimeout(markSeenTimeout);
      }
    };
  }, [unseenPostIds, markBroadcastsAsSeen]);

  if (isPending) {
    return <WhatsNewSkeleton />;
  }

  if (broadcasts.length === 0) {
    return (
      <Flex justify="center" align="center" overscrollBehavior="contain">
        <Text variant="muted">{t('No recent updates from the Sentry team.')}</Text>
      </Flex>
    );
  }

  return (
    <Stack overscrollBehavior="contain" gap="xl" as="ul" padding="0">
      {broadcasts.map((item, idx) => {
        return (
          <Stack key={item.id} as="li">
            <Stack align="start" gap="md">
              <Flex align="center" justify="between" width="100%" gap="md">
                <Flex flex="0 1 auto" minWidth="0">
                  {p => (
                    <ExternalLink
                      {...p}
                      href={item.link}
                      onClick={() =>
                        trackAnalytics('whats_new.link_clicked', {
                          organization,
                          title: item.title,
                          category: item.category,
                        })
                      }
                    >
                      <Text ellipsis bold size="md">
                        {item.title}
                      </Text>
                    </ExternalLink>
                  )}
                </Flex>
                {item.category ? (
                  <Tag variant={item.category === 'feature' ? 'info' : 'muted'}>
                    {BROADCAST_CATEGORIES[item.category]}
                  </Tag>
                ) : null}
              </Flex>
              <Text>
                {item.message}{' '}
                <ExternalLink
                  href={item.link}
                  onClick={() =>
                    trackAnalytics('whats_new.link_clicked', {
                      organization,
                      title: item.title,
                      category: item.category,
                    })
                  }
                >
                  {t('Read more')}
                </ExternalLink>
              </Text>
              {item.mediaUrl ? (
                <BroadcastImage src={item.mediaUrl} alt={item.title} />
              ) : null}
              {idx < broadcasts.length - 1 && <Stack.Separator />}
            </Stack>
          </Stack>
        );
      })}
    </Stack>
  );
}

export function WhatsNewBroadcasts() {
  const {isPending, unseenPostIds, uniqueBroadcasts} = useWhatsNewBroadcasts();

  return (
    <WhatsNewBroadcastList
      unseenPostIds={unseenPostIds}
      isPending={isPending}
      broadcasts={uniqueBroadcasts}
    />
  );
}
