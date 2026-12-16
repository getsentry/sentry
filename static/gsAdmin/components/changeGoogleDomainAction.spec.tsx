import {screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {closeModal} from '@sentry/scraps/modal';

import {triggerGoogleDomainModal} from 'admin/components/changeGoogleDomainAction';

describe('ChangeGoogleDomainAction', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    closeModal();
  });

  it('runs a preview before changing the domain', async () => {
    const previewMock = MockApiClient.addMockResponse({
      url: '/customers/org-slug/migrate-google-domain/',
      method: 'POST',
      body: {dryrun_info: ['user@example.com will be updated']},
    });
    const onUpdated = jest.fn();

    triggerGoogleDomainModal({orgId: 'org-slug', onUpdated});
    const {waitForModalToHide} = renderGlobalModal();

    await userEvent.type(screen.getByRole('textbox', {name: 'New Domain'}), 'new.test');
    await userEvent.click(screen.getByRole('combobox', {name: 'Change Option'}));
    await userEvent.click(screen.getByRole('option', {name: 'Swap'}));
    await userEvent.click(screen.getByRole('button', {name: 'Do Dry Run'}));

    expect(
      await screen.findByText('user@example.com will be updated')
    ).toBeInTheDocument();
    expect(previewMock).toHaveBeenCalledWith(
      '/customers/org-slug/migrate-google-domain/',
      expect.objectContaining({
        method: 'POST',
        data: {append: 'swap', newDomain: 'new.test', dryRun: true},
      })
    );

    const updateMock = MockApiClient.addMockResponse({
      url: '/customers/org-slug/migrate-google-domain/',
      method: 'POST',
      body: {new_domain: 'new.test'},
    });
    await userEvent.click(screen.getByRole('button', {name: 'Update Google Domain(s)'}));

    await waitForModalToHide();
    expect(updateMock).toHaveBeenCalledWith(
      '/customers/org-slug/migrate-google-domain/',
      expect.objectContaining({
        method: 'POST',
        data: {append: 'swap', newDomain: 'new.test', dryRun: false},
      })
    );
    expect(onUpdated).toHaveBeenCalledWith({newDomain: 'new.test'});
  });
});
