import {IconSearch} from '@sentry/icons/search';

import {Stack} from '@sentry/scraps/layout';
import {Select} from '@sentry/scraps/select';
import {Heading, Text} from '@sentry/scraps/text';

import {
  platformOptionGroups,
  type platformOptions,
} from 'sentry/components/onboarding/scm/scmPlatformHelpers';
import {platforms} from 'sentry/data/platforms';
import {t} from 'sentry/locale';
import type {PlatformKey} from 'sentry/types/platform';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';
import type {SelectedRepoScan} from 'sentry/views/onboarding/checklistWorkflow/useChecklistScmData';

import {DetectedFrameworksTable} from './detectedFrameworksTable';

// Deprecated platforms have no install docs to hand off to.
export const FRAMEWORKS = platforms.filter(platform => !platform.deprecated);

export function FrameworkStep() {
  const {scm} = useChecklistData();
  const scan = scm.selectedScan;
  const {selections, selectPlatform} = useChecklistSelections();

  // With no repo there is nothing to detect, so the picker is the whole step.
  if (scan.status === 'none') {
    return (
      <ChecklistStep
        title={t('Choose a framework')}
        description={t('Pick the framework your app uses.')}
      >
        <Stack gap="md">
          <Heading as="h2" size="lg">
            {t('What’s your app built with?')}
          </Heading>
          <FrameworkSelect />
        </Stack>
      </ChecklistStep>
    );
  }

  return (
    <ChecklistStep
      title={t('Choose a framework')}
      description={
        scan.status === 'scanned' && scan.detectedPlatforms.length > 0
          ? t('Pick the framework that Sentry found in your repo, or any other below.')
          : t('Pick the framework your app uses.')
      }
    >
      <RepoScanStatus scan={scan} />
      {scan.status === 'looking-up' || scan.status === 'scanning' ? (
        <DetectedFrameworksTable
          detected={null}
          onPick={selectPlatform}
          providerKey={scm.selectedIntegration?.provider.key}
          repoIdentifier={scan.repo.identifier}
          selectedPlatform={selections.platform}
        />
      ) : scan.status === 'scanned' && scan.detectedPlatforms.length > 0 ? (
        <DetectedFrameworksTable
          detected={scan.detectedPlatforms.toSorted((a, b) => b.priority - a.priority)}
          onPick={selectPlatform}
          providerKey={scm.selectedIntegration?.provider.key}
          repoIdentifier={scan.repo.identifier}
          selectedPlatform={selections.platform}
        />
      ) : null}
      <Stack gap="md">
        <Text bold>{t('All frameworks')}</Text>
        <FrameworkSelect />
      </Stack>
    </ChecklistStep>
  );
}

function FrameworkSelect() {
  const {selections, selectPlatform} = useChecklistSelections();
  return (
    <Select<PlatformKey, PlatformOption>
      aria-label={t('Framework')}
      placeholder={t('Search')}
      options={platformOptionGroups}
      value={selections.platform}
      onChange={option => selectPlatform(option.value)}
      searchable
      leadingItems={<IconSearch size="sm" variant="muted" aria-hidden />}
    />
  );
}

type PlatformOption = (typeof platformOptions)[number];

function RepoScanStatus({scan}: {scan: SelectedRepoScan}) {
  switch (scan.status) {
    case 'unsupported-provider':
      return (
        <Text>
          {t('%s is on a provider that does not support scanning.', scan.repo.name)}
        </Text>
      );
    case 'looking-up':
    case 'scanning':
      return null;
    case 'lookup-failed':
      return (
        <Text variant="danger">{t('Failed to find %s in Sentry', scan.repo.name)}</Text>
      );
    case 'not-linked':
      return (
        <Text>
          {t(
            '%s is not linked to Sentry yet. Linking it is a write, so it is not scanned here.',
            scan.repo.name
          )}
        </Text>
      );
    case 'scan-failed':
      return <Text variant="danger">{t('Scan failed for %s', scan.repo.name)}</Text>;
    case 'scanned':
      return scan.detectedPlatforms.length === 0 ? (
        <Text>{t('Sentry found no frameworks in %s.', scan.repo.identifier)}</Text>
      ) : null;
    default:
      return null;
  }
}
