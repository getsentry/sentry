import {OrganizationFixture} from 'sentry-fixture/organization';

import {LogsConfig} from './logs';

describe('LogsConfig', () => {
  it('returns no parameters for rate aggregates when building table field options', () => {
    const organization = OrganizationFixture();

    const options = LogsConfig.getTableFieldOptions(organization, {});

    expect(options['function:eps']?.value.meta).toEqual({name: 'eps', parameters: []});
    expect(options['function:epm']?.value.meta).toEqual({name: 'epm', parameters: []});
  });
});
