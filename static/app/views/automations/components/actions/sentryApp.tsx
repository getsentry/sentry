import {Fragment} from 'react';
import {IconSettings} from '@sentry/icons/settings';

import {Button} from '@sentry/scraps/button';
import {useModal} from '@sentry/scraps/modal';

import {t, tct} from 'sentry/locale';
import type {Action, ActionHandler} from 'sentry/types/workflowEngine/actions';
import {useActionNodeContext} from 'sentry/views/automations/components/actionNodeContext';
import type {SchemaFormConfig} from 'sentry/views/settings/organizationIntegrations/sentryAppExternalForm';

import {SentryAppRuleModal} from './sentryAppRuleModal';

export function SentryAppDetails({
  action,
  handler,
}: {
  action: Action;
  handler: ActionHandler;
}) {
  const name =
    handler?.sentryApp?.name ||
    // Apps without an alert-rule-action component are services of the webhook handler
    handler?.services?.find(s => s.sentryAppId === action.config.targetIdentifier)
      ?.name ||
    t('unknown SentryApp');
  const title = handler?.sentryApp?.title;

  return title || tct('Notify [name]', {name});
}

export function SentryAppNode() {
  const {action, handler} = useActionNodeContext();

  return (
    <Fragment>
      <SentryAppDetails action={action} handler={handler} />
      {handler?.sentryApp?.settings
        ? tct(' with these [settings]', {settings: <SentryAppActionSettingsButton />})
        : null}
    </Fragment>
  );
}

function SentryAppActionSettingsButton() {
  const {openModal} = useModal();

  const {action, handler, onUpdate} = useActionNodeContext();
  const sentryApp = handler.sentryApp;

  if (!sentryApp?.settings) {
    return null;
  }

  return (
    <Button
      size="sm"
      icon={<IconSettings />}
      onClick={() => {
        openModal(
          deps => (
            <SentryAppRuleModal
              {...deps}
              sentryAppInstallationUuid={sentryApp.installationUuid}
              config={sentryApp.settings as SchemaFormConfig}
              appName={sentryApp.name}
              onSubmitSuccess={(formData: Record<string, any>) =>
                onUpdate({data: {settings: formData.settings}})
              }
              resetValues={action.data}
            />
          ),
          {closeEvents: 'escape-key'}
        );
      }}
    >
      {t('Action Settings')}
    </Button>
  );
}
