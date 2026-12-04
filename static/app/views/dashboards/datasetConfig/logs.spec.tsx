import {OrganizationFixture} from 'sentry-fixture/organization';

import {LogsConfig} from './logs';

describe('LogsConfig', () => {
  describe('getTableFieldOptions', () => {
    it('omits the column parameter when the aggregate takes no argument', () => {
      const options = LogsConfig.getTableFieldOptions(OrganizationFixture(), {});

      expect(options['function:eps']?.value.meta).toEqual({name: 'eps', parameters: []});
      expect(options['function:epm']?.value.meta).toEqual({name: 'epm', parameters: []});
    });

    it('keeps the column parameter when the aggregate takes an argument', () => {
      const options = LogsConfig.getTableFieldOptions(OrganizationFixture(), {});

      expect(options['function:avg']?.value.meta).toEqual({
        name: 'avg',
        parameters: [expect.objectContaining({kind: 'column', required: true})],
      });
    });
  });
});
