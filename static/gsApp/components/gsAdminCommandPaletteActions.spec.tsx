import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {
  GlobalModal,
  makeCloseButton,
  makeClosableHeader,
  ModalBody,
  ModalFooter,
  ModalTitle,
} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import {CommandPaletteProvider} from 'sentry/components/commandPalette/ui/cmdk';
import {CommandPalette} from 'sentry/components/commandPalette/ui/commandPalette';
import {CommandPaletteSlot} from 'sentry/components/commandPalette/ui/commandPaletteSlot';
import {mockElementSize} from 'sentry/utils/fixtures/virtualization';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';

import {GsAdminCommandPaletteActions} from 'getsentry/components/gsAdminCommandPaletteActions';

mockElementSize();

const ONBOARDING_URL = 'https://test-org-tester.sentry.io/onboarding/';

function PaletteWithAdminActions() {
  const closeModal = jest.fn();
  return (
    <CommandPaletteProvider>
      <CommandPaletteSlot name="global">
        <GsAdminCommandPaletteActions />
      </CommandPaletteSlot>
      <div style={{display: 'none'}}>
        <CommandPaletteSlot.Outlet name="global">
          {p => <div {...p} />}
        </CommandPaletteSlot.Outlet>
      </div>
      <CommandPalette
        closeModal={closeModal}
        Body={ModalBody}
        Footer={ModalFooter}
        Header={makeClosableHeader(closeModal)}
        Title={ModalTitle}
        CloseButton={makeCloseButton(closeModal)}
      />
      <GlobalModal />
    </CommandPaletteProvider>
  );
}

async function confirmCreateTestOrg() {
  const input = await screen.findByRole('searchbox', {name: 'Search commands'});
  await userEvent.type(input, 'create test org');
  await userEvent.click(await screen.findByRole('option', {name: /Create test org/}));
  await userEvent.click(await screen.findByRole('button', {name: 'Create test org'}));
}

describe('GsAdminCommandPaletteActions', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
  });

  it('creates a test org and opens its onboarding', async () => {
    const createTestOrg = MockApiClient.addMockResponse({
      url: '/_admin/test-orgs/',
      method: 'POST',
      body: {slug: 'test-org-tester', onboardingUrl: ONBOARDING_URL},
    });

    render(<PaletteWithAdminActions />, {organization: OrganizationFixture()});
    await confirmCreateTestOrg();

    await waitFor(() =>
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(ONBOARDING_URL)
    );
    expect(createTestOrg).toHaveBeenCalledTimes(1);
  });

  it('shows the server error and stays put when creation fails', async () => {
    const detail = 'Created test-org-tester, but could not sponsor it.';
    MockApiClient.addMockResponse({
      url: '/_admin/test-orgs/',
      method: 'POST',
      statusCode: 500,
      body: {detail},
    });
    jest.spyOn(toast, 'error');

    render(<PaletteWithAdminActions />, {organization: OrganizationFixture()});
    await confirmCreateTestOrg();

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(detail));
    expect(testableWindowLocation.assign).not.toHaveBeenCalled();
  });

  it('stays put when the dialog is closed before the org is created', async () => {
    const {promise: creation, resolve: finishCreation} = Promise.withResolvers<void>();
    MockApiClient.addMockResponse({
      url: '/_admin/test-orgs/',
      method: 'POST',
      body: {slug: 'test-org-tester', onboardingUrl: ONBOARDING_URL},
      asyncDelay: creation,
    });
    jest.spyOn(toast, 'success');

    render(<PaletteWithAdminActions />, {organization: OrganizationFixture()});
    await confirmCreateTestOrg();
    await userEvent.click(await screen.findByRole('button', {name: 'Close'}));
    finishCreation();

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        'Created test org test-org-tester.',
        expect.objectContaining({
          action: expect.objectContaining({label: 'Open onboarding'}),
        })
      )
    );
    expect(testableWindowLocation.assign).not.toHaveBeenCalled();
  });
});
