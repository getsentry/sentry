import {EventFixture} from 'sentry-fixture/event';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ContextCard} from 'sentry/components/events/contexts/contextCard';
import type {DeviceContext} from 'sentry/types/event';

import {getDeviceContextData} from './device';

const MOCK_DEVICE_CONTEXT: DeviceContext = {
  name: '', // redacted
  screen_resolution: '1136x768',
  orientation: 'portrait',
  family: 'Android',
  battery_level: 100,
  battery_temperature: 45,
  screen_dpi: 480,
  memory_size: 1055186944,
  timezone: 'America/Los_Angeles',
  external_storage_size: 534761472,
  external_free_storage: 534702080,
  screen_width_pixels: 768,
  low_memory: false,
  simulator: true,
  screen_height_pixels: 1136,
  free_memory: 658702336,
  online: true,
  screen_density: 3,
  type: 'device',
  charging: true,
  model_id: 'NYC',
  brand: 'google',
  storage_size: 817143808,
  boot_time: '2019-12-11T11:38:15Z',
  arch: 'x86',
  manufacturer: 'Google',
  free_storage: 508784640,
  model: 'Android SDK built for x86',
  locale: 'en_US',
  archs: ['arm64-v8a'],
  chipset: 'AOSP ranchu',
  connection_type: 'cellular',
  low_power_mode: false,
  thermal_state: 'nominal',
};

const MOCK_REDACTION = {name: {'': {rem: [['organization:0', 's', 0, 0]], len: 25}}};

describe('DeviceContext', () => {
  it('returns values and according to the parameters', () => {
    // We need to use expect.anything() for some fields as they return React components.
    expect(
      getDeviceContextData({data: MOCK_DEVICE_CONTEXT, event: EventFixture()})
    ).toEqual([
      {key: 'name', subject: 'Name', value: ''},
      {key: 'screen_resolution', subject: 'Screen Resolution', value: '1136x768'},
      {key: 'orientation', subject: 'Orientation', value: 'portrait'},
      {key: 'family', subject: 'Family', value: 'Android'},
      {key: 'battery_level', subject: 'Battery Level', value: '100%'},
      {key: 'battery_temperature', subject: 'Battery Temperature (°C)', value: 45},
      {key: 'screen_dpi', subject: 'Screen DPI', value: 480},
      {key: 'memory_size', subject: 'Memory Size', value: expect.anything()},
      {key: 'timezone', subject: 'Timezone', value: 'America/Los_Angeles'},
      {
        key: 'external_storage_size',
        subject: 'External Storage Size',
        value: expect.anything(),
      },
      {
        key: 'external_free_storage',
        subject: 'External Free Storage',
        value: expect.anything(),
      },
      {key: 'screen_width_pixels', subject: 'Screen Width Pixels', value: 768},
      {key: 'low_memory', subject: 'Low Memory', value: false},
      {key: 'simulator', subject: 'Simulator', value: true},
      {key: 'screen_height_pixels', subject: 'Screen Height Pixels', value: 1136},
      {key: 'free_memory', subject: 'Free Memory', value: expect.anything()},
      {key: 'online', subject: 'Online', value: true},
      {key: 'screen_density', subject: 'Screen Density', value: 3},
      {key: 'charging', subject: 'Charging', value: true},
      {key: 'model_id', subject: 'Model Id', value: 'NYC'},
      {key: 'brand', subject: 'Brand', value: 'google'},
      {key: 'storage_size', subject: 'Storage Size', value: expect.anything()},
      {key: 'boot_time', subject: 'Boot Time', value: expect.anything()},
      {key: 'arch', subject: 'Architecture', value: 'x86'},
      {key: 'manufacturer', subject: 'Manufacturer', value: 'Google'},
      {key: 'free_storage', subject: 'Free Storage', value: expect.anything()},
      {key: 'model', subject: 'Model', value: expect.anything()},
      {key: 'locale', subject: 'Locale', value: 'en_US'},
      {key: 'archs', subject: 'Architectures', value: ['arm64-v8a']},
      {key: 'chipset', subject: 'Chipset', value: 'AOSP ranchu'},
      {key: 'connection_type', subject: 'Connection Type', value: 'cellular'},
      {key: 'low_power_mode', subject: 'Low Power Mode', value: false},
      {key: 'thermal_state', subject: 'Thermal State', value: 'nominal'},
    ]);
  });

  it('shows inferred screen values when only the resolution is sent', () => {
    render(
      <ContextCard
        event={EventFixture()}
        type="device"
        alias="device"
        value={{type: 'device', screen_resolution: '1920x1080'}}
      />
    );

    expect(screen.getByText('1920x1080 (FHD)')).toBeInTheDocument();
    expect(screen.getByText('1920')).toBeInTheDocument();
    expect(screen.getByText('1080')).toBeInTheDocument();
  });

  it('shows the inferred resolution when only screen pixels are sent', () => {
    render(
      <ContextCard
        event={EventFixture()}
        type="device"
        alias="device"
        value={{type: 'device', screen_width_pixels: 1280, screen_height_pixels: 720}}
      />
    );

    expect(screen.getByText('1280x720 (WXGA)')).toBeInTheDocument();
  });

  it('renders with meta annotations correctly', () => {
    const event = EventFixture({_meta: {contexts: {device: MOCK_REDACTION}}});

    render(
      <ContextCard
        event={event}
        type="device"
        alias="device"
        value={{...MOCK_DEVICE_CONTEXT, name: ''}}
      />
    );

    expect(screen.getByText('Device')).toBeInTheDocument();
    expect(screen.getByText('Orientation')).toBeInTheDocument();
    expect(screen.getByText('portrait')).toBeInTheDocument();
    expect(screen.getByText('Name')).toBeInTheDocument();
    expect(screen.getByText(/redacted/)).toBeInTheDocument();
  });
});
