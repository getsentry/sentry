import {Fragment} from 'react';

import {Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Heading} from '@sentry/scraps/text';

import type {IntegrationProvider} from 'sentry/types/integrations';
import {IntegrationContext} from 'sentry/views/settings/organizationIntegrations/integrationContext';

import {AddIntegrationRow} from './addIntegrationRow';
import type {MessagingIntegrationAnalyticsView} from './setupMessagingIntegrationButton';

type Props = ModalRenderProps & {
  analyticsView: MessagingIntegrationAnalyticsView;
  headerContent: React.ReactNode;
  providers: IntegrationProvider[];
  bodyContent?: React.ReactNode;
  onAddIntegration?: () => void;
  // `analyticsView` identifies the install flow; `variant` identifies the SCM or
  // legacy project-creation experience.
  variant?: 'scm' | 'legacy';
};

export function MessagingIntegrationModal({
  closeModal,
  Header,
  Body,
  headerContent,
  bodyContent,
  providers,
  onAddIntegration,
  analyticsView,
  variant,
}: Props) {
  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h1" size="xl">
          {headerContent}
        </Heading>
      </Header>
      <Body>
        <p>{bodyContent}</p>
        <Stack gap="xl">
          {providers.map(provider => {
            return (
              <IntegrationContext
                key={provider.key}
                value={{
                  provider,
                  type: 'first_party',
                  installStatus: 'Not Installed',
                  analyticsParams: {
                    already_installed: false,
                    view: analyticsView,
                    ...(variant ? {variant} : {}),
                  },
                  onAddIntegration,
                }}
              >
                <AddIntegrationRow onClick={closeModal} />
              </IntegrationContext>
            );
          })}
        </Stack>
      </Body>
    </Fragment>
  );
}
