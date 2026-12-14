import {Button} from '@sentry/scraps/button';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {Loading} from 'sentry/views/onboarding/checklistWorkflow/checklistDebug';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';

import {ChoiceList} from './choiceList';

export function ScmProviderStep() {
  const {scm} = useChecklistData();
  const {selections, selectProvider} = useChecklistSelections();
  const {providers} = scm;

  return (
    <ChecklistStep
      title={t('Connect code')}
      description={t(
        'Choose where your code lives. Sentry reads it to suggest how to set up.'
      )}
      footerEnd={
        <Button variant="transparent" onClick={() => selectProvider(null)}>
          {t('Continue without code')}
        </Button>
      }
    >
      {providers.isPending ? (
        <Loading label={t('Loading SCM providers and connected integrations')} />
      ) : providers.isError ? (
        <Text variant="danger">{t('Failed to load SCM providers')}</Text>
      ) : (
        <ChoiceList
          label={t('Provider')}
          value={selections.provider}
          onChange={selectProvider}
          choices={providers.scmProviders.map(provider => {
            const connectedCount = providers.activeIntegrations.filter(
              integration => integration.provider.key === provider.key
            ).length;
            return {
              value: provider.key,
              label: provider.name,
              badge: connectedCount > 0 ? t('%s connected', connectedCount) : null,
            };
          })}
        />
      )}
    </ChecklistStep>
  );
}
