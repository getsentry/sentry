import * as Sentry from '@sentry/react';

import {render} from 'sentry-test/reactTestingLibrary';

import {CompactSelect} from '@sentry/scraps/compactSelect';
import {slot} from '@sentry/scraps/slot';

import {ScrapsProviders} from './index';

it('logs duplicate CompactSelect keys through the app provider', () => {
  render(
    <ScrapsProviders>
      <CompactSelect
        menuTitle="Environments"
        value="production"
        onChange={() => {}}
        options={[
          {value: 'production', label: 'Production'},
          {value: 'production', label: 'Duplicate'},
        ]}
      />
    </ScrapsProviders>
  );

  expect(Sentry.logger.error).toHaveBeenCalledWith(
    'CompactSelect has duplicate option keys',
    {
      component_title: 'Environments',
      duplicate_option_key_count: 1,
      duplicate_option_key_signature: 'production',
      has_sections: false,
      option_count: 2,
      virtualize_threshold: 150,
    }
  );
});

it('captures a missing Slot provider once in production', () => {
  const originalNodeEnv = process.env.NODE_ENV;
  process.env.NODE_ENV = 'production';
  const Slot = slot(['diagnostics-test'] as const);
  try {
    render(
      <ScrapsProviders>
        <Slot name="diagnostics-test">First</Slot>
        <Slot name="diagnostics-test">Second</Slot>
      </ScrapsProviders>
    );

    expect(Sentry.captureException).toHaveBeenCalledTimes(1);
    expect(Sentry.captureException).toHaveBeenCalledWith(
      new Error(
        '<Slot.Consumer> for slot "diagnostics-test" rendered without a <Slot.Provider>'
      ),
      {
        level: 'warning',
        tags: {'slot.component': 'Consumer', 'slot.name': 'diagnostics-test'},
        fingerprint: ['slot-missing-provider', 'Consumer', 'diagnostics-test'],
      }
    );
  } finally {
    process.env.NODE_ENV = originalNodeEnv;
  }
});
