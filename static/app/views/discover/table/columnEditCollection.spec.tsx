import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import type {Organization} from 'sentry/types/organization';

import {ColumnEditCollection} from './columnEditCollection';

describe('ColumnEditCollection', () => {
  let organization: Organization;

  beforeEach(() => {
    organization = OrganizationFixture();
  });

  it('renders the Add an Equation button', () => {
    render(
      <ColumnEditCollection
        columns={[]}
        fieldOptions={{}}
        onChange={jest.fn()}
        organization={organization}
      />
    );

    expect(screen.getByText('Add an Equation')).toBeInTheDocument();
  });
});
