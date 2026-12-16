import {Fragment} from 'react';
import styled from '@emotion/styled';

import type {ModalRenderProps} from '@sentry/scraps/modal/store';
import {closeModal} from '@sentry/scraps/modal/store';
import {Heading} from '@sentry/scraps/text';

import {tct} from 'sentry/locale';
import {
  SentryAppExternalForm,
  type SchemaFormConfig,
} from 'sentry/views/settings/organizationIntegrations/sentryAppExternalForm';

type OnSubmitSuccess = (
  response: any,
  instance?: unknown,
  id?: string,
  change?: {new: unknown; old: unknown}
) => void;

type Props = ModalRenderProps & {
  appName: string;
  config: SchemaFormConfig;
  onSubmitSuccess: OnSubmitSuccess;
  resetValues: Record<string, any>;
  sentryAppInstallationUuid: string;
};

export function SentryAppRuleModal({
  Header,
  Body,
  sentryAppInstallationUuid,
  appName,
  config,
  resetValues,
  onSubmitSuccess,
}: Props) {
  const handleSubmitSuccess: OnSubmitSuccess = (...params) => {
    onSubmitSuccess(...params);
    closeModal();
  };
  const formConfig = resetValues?.formFields || config;

  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h4">{tct('[name] Settings', {name: appName})}</Heading>
        {config.description && <Description>{config.description}</Description>}
      </Header>
      <Body>
        <SentryAppExternalForm
          sentryAppInstallationUuid={sentryAppInstallationUuid}
          appName={appName}
          config={formConfig}
          element="alert-rule-action"
          action="create"
          onSubmitSuccess={handleSubmitSuccess}
          resetValues={{settings: resetValues?.settings}}
        />
      </Body>
    </Fragment>
  );
}

const Description = styled('div')`
  padding-top: 0;
  color: ${p => p.theme.tokens.content.secondary};
`;
