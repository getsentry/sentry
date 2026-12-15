import {useState} from 'react';

import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {platforms} from 'sentry/data/platforms';
import {t} from 'sentry/locale';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';
import type {SelectedRepoScan} from 'sentry/views/onboarding/checklistWorkflow/useChecklistScmData';

import {DetectedFrameworksTable} from './detectedFrameworksTable';
import {FrameworkPickerTable} from './frameworkPickerTable';

// Deprecated platforms have no install docs to hand off to.
export const FRAMEWORKS = platforms.filter(platform => !platform.deprecated);

export function FrameworkStep() {
  const {scm} = useChecklistData();
  const scan = scm.selectedScan;
  const isDetecting = scan.status === 'looking-up' || scan.status === 'scanning';
  const hasDetected = scan.status === 'scanned' && scan.detectedPlatforms.length > 0;
  const {selections, selectPlatform} = useChecklistSelections();
  // A framework picked from the full list stays in view when the user comes
  // back to this step.
  const [showAll, setShowAll] = useState(
    () =>
      selections.platform !== null &&
      !(
        hasDetected &&
        scan.detectedPlatforms.some(item => item.platform === selections.platform)
      )
  );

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
          <FrameworkPicker />
        </Stack>
      </ChecklistStep>
    );
  }

  return (
    <ChecklistStep
      title={t('Choose a framework')}
      description={t('Pick the framework your app uses.')}
    >
      <RepoScanStatus scan={scan} />
      {scan.status === 'looking-up' || scan.status === 'scanning' ? (
        <DetectedFrameworksTable
          detected={null}
          onPick={selectPlatform}
          repoIdentifier={scan.repo.identifier}
          selectedPlatform={selections.platform}
        />
      ) : hasDetected ? (
        <DetectedFrameworksTable
          detected={scan.detectedPlatforms.toSorted((a, b) => b.priority - a.priority)}
          onPick={selectPlatform}
          repoIdentifier={scan.repo.identifier}
          selectedPlatform={selections.platform}
        />
      ) : null}
      {/* While detection has frameworks to offer, the full list waits behind a
          link so the detected ones stay the obvious choice. */}
      {(isDetecting || hasDetected) && !showAll ? (
        <Flex>
          <Button variant="link" aria-expanded={false} onClick={() => setShowAll(true)}>
            {t('Not what you’re building? Pick another.')}
          </Button>
        </Flex>
      ) : (
        <Stack gap="md">
          <Heading as="h2" size="lg">
            {t('All frameworks')}
          </Heading>
          <FrameworkPicker autoFocus={showAll} />
        </Stack>
      )}
    </ChecklistStep>
  );
}

function FrameworkPicker({autoFocus}: {autoFocus?: boolean}) {
  const {selections, selectPlatform} = useChecklistSelections();
  return (
    <FrameworkPickerTable
      autoFocus={autoFocus}
      onPick={selectPlatform}
      selectedPlatform={selections.platform}
    />
  );
}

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
