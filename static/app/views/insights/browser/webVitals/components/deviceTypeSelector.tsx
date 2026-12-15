import {useState} from 'react';

import {DrawerHeader} from '@sentry/scraps/drawer';
import {Tabs} from '@sentry/scraps/tabs';

import {t} from 'sentry/locale';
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

/**
 * The drawer header, with the device types as tabs when there's a choice. The
 * tabs sit in the header, as in the chart context drawer, so it's clear they
 * change everything in the panel and they stay in view while it scrolls.
 */
export function DeviceTypeDrawerHeader({
  value,
  onChange,
  canSelectDeviceType,
}: {
  canSelectDeviceType: boolean;
  onChange: (value: DeviceType) => void;
  value: DeviceType;
}) {
  if (!canSelectDeviceType) {
    return <DrawerHeader />;
  }

  return (
    <DrawerHeader>
      <Tabs<DeviceType>
        aria-label={t('Device type')}
        value={value}
        onChange={onChange}
        size="sm"
      >
        {({TabList}) => (
          <TabList variant="floating">
            <TabList.Item key="desktop">{t('Desktop Web')}</TabList.Item>
            <TabList.Item key="mobile">{t('Mobile Web')}</TabList.Item>
          </TabList>
        )}
      </Tabs>
    </DrawerHeader>
  );
}
