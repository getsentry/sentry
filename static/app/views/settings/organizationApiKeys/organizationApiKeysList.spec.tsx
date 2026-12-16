import {DeprecatedApiKeyFixture} from 'sentry-fixture/deprecatedApiKey';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {OrganizationApiKeysList} from './organizationApiKeysList';

describe('OrganizationApiKeysList', () => {
  it('opens a modal when trying to delete a key', async () => {
    render(
      <OrganizationApiKeysList
        organization={OrganizationFixture()}
        keys={[DeprecatedApiKeyFixture()]}
        busy={false}
        loading={false}
        onRemove={jest.fn()}
        onAddApiKey={jest.fn()}
      />
    );
    renderGlobalModal();

    // Click remove button
    await userEvent.click(await screen.findByRole('button', {name: 'Remove API Key'}));

    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });
});
