import {render, screen} from 'sentry-test/reactTestingLibrary';

import {iOSDeviceMapping} from 'sentry/constants/iosDeviceList';

import {DeviceName, deviceNameMapper} from './deviceName';

describe('DeviceName', () => {
  it('renders device name if module is loaded', async () => {
    render(<DeviceName value="iPhone8,2" />);
    expect(await screen.findByText('iPhone 6s Plus')).toBeInTheDocument();
  });

  it('renders device name if name helper returns undefined', async () => {
    render(<DeviceName value="iPhone8,2FunkyValue" />);

    expect(await screen.findByText('iPhone8,2FunkyValue')).toBeInTheDocument();
  });

  it('maps every identifier of the device list', async () => {
    // The list is only downloaded for models that look like an Apple
    // identifier, a new kind of identifier has to be added to that pattern
    render(<DeviceName value="iPhone8,2" />);
    await screen.findByText('iPhone 6s Plus');

    const identifiers = Object.keys(iOSDeviceMapping);
    expect(identifiers.map(deviceNameMapper)).toEqual(Object.values(iOSDeviceMapping));
  });
});
