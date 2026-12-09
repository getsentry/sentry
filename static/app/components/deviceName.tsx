import {useSyncExternalStore} from 'react';

type DeviceMapping = Record<string, string>;

/**
 * Every identifier in `sentry/constants/iosDeviceList`, e.g. `iPhone8,2`. The
 * list is only downloaded once a model looks like one of them.
 */
const APPLE_DEVICE_IDENTIFIER =
  /^(?:iPhone|iPad|iPod|Watch|AppleTV|HomeAccessory|RealityDevice)\d+,\d+$/;

let deviceMapping: DeviceMapping | undefined;
let pending: Promise<void> | undefined;
const listeners = new Set<() => void>();

function loadDeviceMapping() {
  pending ??= import('sentry/constants/iosDeviceList').then(
    ({iOSDeviceMapping}) => {
      deviceMapping = iOSDeviceMapping;
      for (const listener of listeners) {
        listener();
      }
    },
    () => {
      pending = undefined;
    }
  );
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function getDeviceMapping() {
  return deviceMapping;
}

/**
 * Maps an Apple device identifier to its model name. The first Apple
 * identifier starts the download of the mapping and comes back unchanged until
 * it arrives; render `DeviceName` to pick the name up when it does.
 */
export function deviceNameMapper(model: string | undefined): string | null {
  // If we have no model, render nothing
  if (typeof model !== 'string') {
    return null;
  }

  const [identifier, ...rest] = model.split(' ');

  if (!APPLE_DEVICE_IDENTIFIER.test(identifier!)) {
    return model;
  }

  if (!deviceMapping) {
    loadDeviceMapping();
    return model;
  }

  const modelName = deviceMapping[identifier!];
  return modelName === undefined ? model : `${modelName} ${rest.join(' ')}`.trim();
}

interface DeviceNameProps {
  value: string;
  children?: (name: string) => React.ReactNode;
}

/**
 * This is used to map iOS Device Names to model name.
 */
function DeviceName({value, children}: DeviceNameProps): React.ReactElement | null {
  // Renders again with the model name once the mapping is downloaded
  useSyncExternalStore(subscribe, getDeviceMapping);
  const deviceName = deviceNameMapper(value);

  return deviceName ? (
    <span data-test-id="loaded-device-name">
      {children ? children(deviceName) : deviceName}
    </span>
  ) : null;
}

export {DeviceName};
