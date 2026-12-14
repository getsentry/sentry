import {Fragment} from 'react';

import {Button} from '@sentry/scraps/button';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {Loading} from 'sentry/views/onboarding/checklistWorkflow/checklistDebug';

export function ScmProviderStep() {
  const {scm} = useChecklistData();
  const {selections, selectProvider} = useChecklistSelections();
  const {providers} = scm;

  if (providers.isPending) {
    return <Loading label={t('Loading SCM providers and connected integrations')} />;
  }
  if (providers.isError) {
    return <Text variant="danger">{t('Failed to load SCM providers')}</Text>;
  }

  return (
    <Fragment>
      <Flex gap="md" wrap="wrap">
        {providers.scmProviders.map(provider => {
          const isSelected = selections.provider === provider.key;
          const connectedCount = providers.activeIntegrations.filter(
            integration => integration.provider.key === provider.key
          ).length;
          return (
            <Button
              key={provider.key}
              aria-pressed={isSelected}
              variant={isSelected ? 'primary' : 'secondary'}
              onClick={() => selectProvider(provider.key)}
            >
              {t('%s (%s connected)', provider.name, connectedCount)}
            </Button>
          );
        })}
      </Flex>
      <Flex>
        <Button variant="link" onClick={() => selectProvider(null)}>
          {t('Continue without source control')}
        </Button>
      </Flex>
    </Fragment>
  );
}
