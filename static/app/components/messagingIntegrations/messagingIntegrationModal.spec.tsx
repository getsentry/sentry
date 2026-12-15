import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {
  makeClosableHeader,
  makeCloseButton,
  ModalBody,
  ModalFooter,
  ModalTitle,
} from '@sentry/scraps/modal';

import {MessagingIntegrationModal} from './messagingIntegrationModal';
import {MessagingIntegrationAnalyticsView} from './setupMessagingIntegrationButton';

jest.mock('sentry/actionCreators/modal');

describe('MessagingIntegrationModal', () => {
  const organization = OrganizationFixture();
  const providerKeys = ['slack', 'discord', 'msteams'];
  const providers = providerKeys.map(providerKey =>
    GitHubIntegrationProviderFixture({key: providerKey})
  );

  const getComponent = (closeModal = jest.fn(), props = {}) => (
    <MessagingIntegrationModal
      closeModal={closeModal}
      Header={makeClosableHeader(() => {})}
      Title={ModalTitle}
      Body={ModalBody}
      headerContent="Connect with a messaging tool"
      bodyContent="Receive alerts and digests right where you work."
      providers={providers}
      CloseButton={makeCloseButton(() => {})}
      Footer={ModalFooter}
      analyticsView={MessagingIntegrationAnalyticsView.PROJECT_CREATION}
      {...props}
    />
  );

  it('renders', async () => {
    render(getComponent(), {organization});

    const heading = await screen.findByRole('heading', {
      name: /connect with a messaging tool/i,
    });
    expect(heading).toBeInTheDocument();
    const buttons = await screen.findAllByRole('button', {name: /add integration/i});
    expect(buttons).toHaveLength(providerKeys.length);
  });
});
