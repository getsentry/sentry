import {Fragment} from 'react';

import {Button} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {Loading} from 'sentry/views/onboarding/checklistWorkflow/checklistDebug';

export function RepoStep() {
  const {scm} = useChecklistData();
  const {selections, selectRepo} = useChecklistSelections();
  const provider = scm.providers.scmProviders.find(p => p.key === selections.provider);
  const providerName = provider?.name ?? selections.provider;

  return (
    <Fragment>
      {scm.integrationRepos.length === 0 ? (
        <Text>
          {t(
            'No %s integration is connected. Connecting one is a write, so it is not done here.',
            providerName
          )}
        </Text>
      ) : null}
      {scm.integrationRepos.map(entry => {
        const isSelectedIntegration =
          selections.repo?.integrationId === entry.integration.id;
        return (
          <Stack key={entry.integration.id} gap="xs">
            <Text bold>{t('Repos in %s', entry.integration.name)}</Text>
            {entry.isPending ? (
              <Loading label={t('Loading repos exposed by %s', entry.integration.name)} />
            ) : entry.isError ? (
              <Text variant="danger">
                {t('Failed to load repos exposed by %s', entry.integration.name)}
              </Text>
            ) : (
              <CompactSelect
                search
                value={isSelectedIntegration ? selections.repo?.identifier : undefined}
                onChange={option =>
                  selectRepo({
                    integrationId: entry.integration.id,
                    identifier: option.value,
                  })
                }
                options={entry.repos.map(repo => ({
                  value: repo.identifier,
                  label: repo.name,
                }))}
                trigger={triggerProps => (
                  <OverlayTrigger.Button {...triggerProps}>
                    {isSelectedIntegration && selections.repo
                      ? selections.repo.identifier
                      : t('Pick a repo (%s)', entry.repos.length)}
                  </OverlayTrigger.Button>
                )}
              />
            )}
          </Stack>
        );
      })}
      <Flex>
        <Button variant="link" onClick={() => selectRepo(null)}>
          {t('Continue without a repo')}
        </Button>
      </Flex>
    </Fragment>
  );
}
