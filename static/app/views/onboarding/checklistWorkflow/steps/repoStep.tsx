import {Fragment, useState} from 'react';
import {IconSearch} from '@sentry/icons/search';

import {Button} from '@sentry/scraps/button';
import {InputGroup} from '@sentry/scraps/input';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {Loading} from 'sentry/views/onboarding/checklistWorkflow/checklistDebug';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';
import type {RepoSelection} from 'sentry/views/onboarding/checklistWorkflow/useChecklistScmData';

import {ChoiceList} from './choiceList';

// Integration ids are numeric, so the first colon always ends the id even
// though repo identifiers can hold anything.
function toChoiceValue({integrationId, identifier}: RepoSelection) {
  return `${integrationId}:${identifier}`;
}

function fromChoiceValue(value: string): RepoSelection {
  const separator = value.indexOf(':');
  return {
    integrationId: value.slice(0, separator),
    identifier: value.slice(separator + 1),
  };
}

export function RepoStep() {
  const organization = useOrganization();
  const {scm} = useChecklistData();
  const {selections, selectRepo} = useChecklistSelections();
  const [query, setQuery] = useState('');

  const provider = scm.providers.scmProviders.find(p => p.key === selections.provider);
  const providerName = provider?.name ?? selections.provider ?? '';
  const entries = scm.integrationRepos;
  const [onlyEntry] = entries;
  const accounts = entries.map(entry => entry.integration.name);

  const repos = entries.flatMap(entry =>
    entry.repos.map(repo => ({repo, integration: entry.integration}))
  );
  const search = query.trim().toLowerCase();
  const matches = search
    ? repos.filter(({repo}) => repo.identifier.toLowerCase().includes(search))
    : repos;

  return (
    <ChecklistStep
      title={t('Choose a repository')}
      description={[providerName, ...accounts].join(' • ')}
      footerStart={
        entries.length === 1 && onlyEntry ? (
          <Text variant="muted">
            {tct('Missing a repo? [link:Manage the integration]', {
              link: (
                <Link
                  to={`/settings/${organization.slug}/integrations/${onlyEntry.integration.provider.key}/${onlyEntry.integration.id}/`}
                />
              ),
            })}
          </Text>
        ) : null
      }
      footerEnd={
        <Button variant="transparent" onClick={() => selectRepo(null)}>
          {t('Continue without code')}
        </Button>
      }
    >
      {entries.length === 0 ? (
        <Text>
          {t(
            'No %s integration is connected. Connecting one is a write, so it is not done here.',
            providerName
          )}
        </Text>
      ) : entries.some(entry => entry.isPending) ? (
        <Loading label={t('Loading repos exposed by %s', accounts.join(', '))} />
      ) : (
        <Fragment>
          {entries
            .filter(entry => entry.isError)
            .map(entry => (
              <Text key={entry.integration.id} variant="danger">
                {t('Failed to load repos exposed by %s', entry.integration.name)}
              </Text>
            ))}
          <InputGroup>
            <InputGroup.LeadingItems disablePointerEvents>
              <IconSearch />
            </InputGroup.LeadingItems>
            <InputGroup.Input
              size="md"
              aria-label={t('Search repositories')}
              placeholder={t('Search %s repositories', repos.length)}
              value={query}
              onChange={event => setQuery(event.target.value)}
            />
          </InputGroup>
          {matches.length === 0 ? (
            <Text variant="muted">{t('No repositories match.')}</Text>
          ) : (
            <ChoiceList
              label={t('Repository')}
              value={selections.repo ? toChoiceValue(selections.repo) : null}
              onChange={value => selectRepo(fromChoiceValue(value))}
              choices={matches.map(({repo, integration}) => ({
                value: toChoiceValue({
                  integrationId: integration.id,
                  identifier: repo.identifier,
                }),
                label: repo.identifier,
                // Two accounts can hold repos with the same name.
                detail: entries.length > 1 ? integration.name : null,
              }))}
            />
          )}
        </Fragment>
      )}
    </ChecklistStep>
  );
}
