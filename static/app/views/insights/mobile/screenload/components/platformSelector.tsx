import {useQueryStates} from 'nuqs';
import {PlatformIcon} from 'platformicons';

import {Flex} from '@sentry/scraps/layout';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';

import {t} from 'sentry/locale';
import {localStorageWrapper} from 'sentry/utils/localStorage';
import {parseAsScalar} from 'sentry/utils/url/parseAsScalar';
import {
  DEFAULT_PLATFORM,
  PLATFORM_LOCAL_STORAGE_KEY,
  PLATFORM_QUERY_PARAM,
} from 'sentry/views/insights/mobile/common/queries/useCrossPlatformProject';
import {MobileCursors} from 'sentry/views/insights/mobile/screenload/constants';

export function PlatformSelector() {
  const [params, setParams] = useQueryStates(
    {[PLATFORM_QUERY_PARAM]: parseAsScalar, [MobileCursors.SCREENS_TABLE]: parseAsScalar},
    {history: 'push'}
  );
  const platform =
    params[PLATFORM_QUERY_PARAM] ??
    localStorageWrapper.getItem(PLATFORM_LOCAL_STORAGE_KEY) ??
    DEFAULT_PLATFORM;

  return (
    <Flex>
      <SegmentedControl
        value={platform}
        aria-label={t('Filter platform')}
        onChange={val => {
          localStorageWrapper.setItem(PLATFORM_LOCAL_STORAGE_KEY, val);
          setParams({[PLATFORM_QUERY_PARAM]: val, [MobileCursors.SCREENS_TABLE]: null});
        }}
      >
        <SegmentedControl.Item
          key="Android"
          aria-label={t('Android')}
          icon={<PlatformIcon format="lg" size={28} platform="android" />}
        />
        <SegmentedControl.Item
          key="iOS"
          aria-label={t('iOS')}
          icon={
            <PlatformIcon format="lg" size={28} platform="apple" aria-label={t('iOS')} />
          }
        />
      </SegmentedControl>
    </Flex>
  );
}
