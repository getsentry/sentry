import {useMemo} from 'react';

import {iOSDeviceMapping} from 'sentry/constants/iosDeviceList';

export function deviceNameMapper(model: string | undefined): string | null {
  // If we have no model, render nothing
  if (typeof model !== 'string') {
    return null;
  }

  const [identifier, ...rest] = model.split(' ');

  const modelName = iOSDeviceMapping[identifier!];
  return modelName === undefined ? model : `${modelName} ${rest.join(' ')}`.trim();
}

/**
 * Finds the Apple model identifiers whose readable name contains the search text,
 * e.g. "iPhone 13" finds iPhone14,5. Returns nothing when the text is part of an
 * identifier, since a search by identifier already covers it.
 */
export function findDevicesByName(search: string): string[] {
  const query = search.trim().toLowerCase();
  const devices = Object.entries(iOSDeviceMapping);

  if (!query || devices.some(([id]) => id.toLowerCase().includes(query))) {
    return [];
  }

  return devices
    .filter(([, name]) => name.toLowerCase().includes(query))
    .map(([id]) => id);
}

interface DeviceNameProps {
  value: string;
  children?: (name: string) => React.ReactNode;
}

/**
 * This is used to map iOS Device Names to model name.
 */
export function DeviceName({
  value,
  children,
}: DeviceNameProps): React.ReactElement | null {
  const deviceName = useMemo(() => deviceNameMapper(value), [value]);

  return deviceName ? (
    <span data-test-id="loaded-device-name">
      {children ? children(deviceName) : deviceName}
    </span>
  ) : null;
}
