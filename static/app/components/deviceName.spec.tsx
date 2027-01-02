import {render, screen} from 'sentry-test/reactTestingLibrary';

import {DeviceName, findDevicesByName} from './deviceName';

describe('DeviceName', () => {
  it('renders device name if module is loaded', async () => {
    render(<DeviceName value="iPhone8,2" />);
    expect(await screen.findByText('iPhone 6s Plus')).toBeInTheDocument();
  });

  it('renders device name if name helper returns undefined', async () => {
    render(<DeviceName value="iPhone8,2FunkyValue" />);

    expect(await screen.findByText('iPhone8,2FunkyValue')).toBeInTheDocument();
  });
});

describe('findDevicesByName', () => {
  it('finds every identifier with a matching readable name', () => {
    expect(findDevicesByName('iphone 13 pro')).toEqual(['iPhone14,2', 'iPhone14,3']);
  });

  it.each(['', '  ', 'iPhone', 'iPhone14,5', 'Pixel 9'])(
    'finds nothing for "%s"',
    text => {
      expect(findDevicesByName(text)).toEqual([]);
    }
  );
});
