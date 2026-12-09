import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {
  GlobalModal,
  makeCloseButton,
  makeClosableHeader,
  ModalBody,
  ModalFooter,
} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import {CommandPaletteProvider} from 'sentry/components/commandPalette/ui/cmdk';
import {CommandPalette} from 'sentry/components/commandPalette/ui/commandPalette';
import {CommandPaletteSlot} from 'sentry/components/commandPalette/ui/commandPaletteSlot';
import {mockElementSize} from 'sentry/utils/fixtures/virtualization';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';

import {GsAdminCommandPaletteActions} from 'getsentry/components/gsAdminCommandPaletteActions';

mockElementSize();

const ONBOARDING_URL = 'https://onboarding-test-tester.sentry.io/onboarding/';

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
        CloseButton={makeCloseButton(closeModal)}
      />
      <GlobalModal />
    </CommandPaletteProvider>
  );
}

async function confirmTestOnboardingFlow() {
  const input = await screen.findByRole('searchbox', {name: 'Search commands'});
  await userEvent.type(input, 'test onboarding');
  await userEvent.click(
    await screen.findByRole('option', {name: /Test onboarding flow/})
  );
  await userEvent.click(await screen.findByRole('button', {name: 'Create test org'}));
}

describe('GsAdminCommandPaletteActions', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
  });

  it('creates a test org and opens its onboarding', async () => {
    const createTestOrg = MockApiClient.addMockResponse({
      url: '/_admin/onboarding-test-org/',
      method: 'POST',
      body: {slug: 'onboarding-test-tester', onboardingUrl: ONBOARDING_URL},
    });

    render(<PaletteWithAdminActions />, {organization: OrganizationFixture()});
    await confirmTestOnboardingFlow();

    await waitFor(() =>
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(ONBOARDING_URL)
    );
    expect(createTestOrg).toHaveBeenCalledTimes(1);
  });

  it('shows the server error and stays put when creation fails', async () => {
    const detail = 'Created onboarding-test-tester, but could not sponsor it.';
    MockApiClient.addMockResponse({
      url: '/_admin/onboarding-test-org/',
      method: 'POST',
      statusCode: 500,
      body: {detail},
    });
    jest.spyOn(toast, 'error');

    render(<PaletteWithAdminActions />, {organization: OrganizationFixture()});
    await confirmTestOnboardingFlow();

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(detail));
    expect(testableWindowLocation.assign).not.toHaveBeenCalled();
  });
});
