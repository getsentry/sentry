import {useState} from 'react';

import {Badge} from '@sentry/scraps/badge';
import {DrawerHeader} from '@sentry/scraps/drawer';
import {getDuration} from '@sentry/scraps/duration';
import {Flex} from '@sentry/scraps/layout';
import {Tabs} from '@sentry/scraps/tabs';

import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import type {WebVitals} from 'sentry/views/insights/browser/webVitals/types';
import {
  getSharedDeviceType,
  type DeviceType,
} from 'sentry/views/insights/browser/webVitals/utils/deviceType';
import type {BrowserType} from 'sentry/views/insights/browser/webVitals/utils/queryParameterDecoders/browserType';

/**
 * Picks the device type the panel shows. When the browser filter only has one
 * device type, that type wins and there's nothing to choose.
 */
export function useDeviceType(browserTypes: BrowserType[]) {
  const [selectedDeviceType, setSelectedDeviceType] = useState<DeviceType>('desktop');
  const sharedDeviceType = getSharedDeviceType(browserTypes);

  return {
    deviceType: sharedDeviceType ?? selectedDeviceType,
    setDeviceType: setSelectedDeviceType,
    canSelectDeviceType: sharedDeviceType === undefined,
  };
}

export function formatWebVitalValue(webVital: WebVitals, value: number | undefined) {
  if (value === undefined) {
    return;
  }
  return webVital === 'cls'
    ? value.toFixed(2)
    : getDuration(value / 1000, {precision: 2, style: 'short'});
}

/**
 * The drawer header, with the device types as tabs when there's a choice. The
 * tabs sit in the header, as in the chart context drawer, so it's clear they
 * change everything in the panel and they stay in view while it scrolls.
 */
export function DeviceTypeDrawerHeader({
  value,
  onChange,
  canSelectDeviceType,
  values,
}: {
  canSelectDeviceType: boolean;
  onChange: (value: DeviceType) => void;
  value: DeviceType;
  /** The vital's value for each device type, shown in its tab. */
  values: Record<DeviceType, string | undefined>;
}) {
  if (!canSelectDeviceType) {
    return <DrawerHeader />;
  }

  return (
    <DrawerHeader>
      <Tabs<DeviceType> value={value} onChange={onChange} size="sm">
        {({TabList}) => (
          <TabList aria-label={t('Device type')} variant="floating">
            <TabList.Item key="desktop" textValue={t('Desktop Web')}>
              <DeviceTypeTabLabel label={t('Desktop Web')} value={values.desktop} />
            </TabList.Item>
            <TabList.Item key="mobile" textValue={t('Mobile Web')}>
              <DeviceTypeTabLabel label={t('Mobile Web')} value={values.mobile} />
            </TabList.Item>
          </TabList>
        )}
      </Tabs>
    </DrawerHeader>
  );
}

function DeviceTypeTabLabel({label, value}: {label: string; value: string | undefined}) {
  return (
    <Flex align="center" gap="xs">
      {label}
      {defined(value) && <Badge variant="muted">{value}</Badge>}
    </Flex>
  );
}
