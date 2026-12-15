import {Fragment} from 'react';
import {IconSearch} from '@sentry/icons/search';

import {Button} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Select} from '@sentry/scraps/select';
import {StatusIndicator} from '@sentry/scraps/statusIndicator';
import {Heading, Text} from '@sentry/scraps/text';

import {
  platformOptionGroups,
  type platformOptions,
} from 'sentry/components/onboarding/scm/scmPlatformHelpers';
import {Placeholder} from 'sentry/components/placeholder';
import {platforms} from 'sentry/data/platforms';
import {t} from 'sentry/locale';
import type {PlatformKey} from 'sentry/types/platform';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';
import type {SelectedRepoScan} from 'sentry/views/onboarding/checklistWorkflow/useChecklistScmData';

// Deprecated platforms have no install docs to hand off to.
export const FRAMEWORKS = platforms.filter(platform => !platform.deprecated);

export function FrameworkStep() {
  const {scm, detectedPlatforms} = useChecklistData();
  const {selections, selectPlatform} = useChecklistSelections();
  const selectedFramework = FRAMEWORKS.find(p => p.id === selections.platform);

  // With no repo there is nothing to detect, so the picker is the whole step.
  if (scm.selectedScan.status === 'none') {
    return (
      <ChecklistStep
        title={t('Choose a framework')}
        description={t('Pick the framework your app uses.')}
      >
        <Stack gap="md">
          <Heading as="h2" size="lg">
            {t('What’s your app built with?')}
          </Heading>
          <Select<PlatformKey, PlatformOption>
            aria-label={t('Framework')}
            placeholder={t('Search')}
            options={platformOptionGroups}
            value={selections.platform}
            onChange={option => selectPlatform(option.value)}
            searchable
            leadingItems={<IconSearch size="sm" variant="muted" aria-hidden />}
          />
        </Stack>
      </ChecklistStep>
    );
  }

  return (
    <ChecklistStep
      title={t('Choose a framework')}
      description={
        scm.selectedScan.status === 'scanned'
          ? t(
              'Detected in %s. Pick one, or any framework below.',
              scm.selectedScan.repo.name
            )
          : t('Pick the framework your app uses.')
      }
    >
      <RepoScanStatus scan={scm.selectedScan} />
      {scm.selectedScan.status === 'looking-up' ||
      scm.selectedScan.status === 'scanning' ? (
        <DetectingFrameworks repoIdentifier={scm.selectedScan.repo.identifier} />
      ) : detectedPlatforms.length > 0 ? (
        <Fragment>
          <Text bold>{t('Detected in the repo')}</Text>
          <Flex gap="md" wrap="wrap">
            {detectedPlatforms.map(platform => {
              const isSelected = selections.platform === platform;
              return (
                <Button
                  key={platform}
                  aria-pressed={isSelected}
                  variant={isSelected ? 'primary' : 'secondary'}
                  onClick={() => selectPlatform(platform)}
                >
                  {FRAMEWORKS.find(p => p.id === platform)?.name ?? platform}
                </Button>
              );
            })}
          </Flex>
        </Fragment>
      ) : null}
      <Text bold>{t('All frameworks')}</Text>
      <Flex>
        <CompactSelect
          search
          value={selections.platform ?? undefined}
          onChange={option => selectPlatform(option.value)}
          options={FRAMEWORKS.map(p => ({value: p.id, label: p.name}))}
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps}>
              {selectedFramework?.name ?? t('Pick from %s frameworks', FRAMEWORKS.length)}
            </OverlayTrigger.Button>
          )}
        />
      </Flex>
    </ChecklistStep>
  );
}

/**
 * Holds the place of the detected framework buttons, at their size, so the
 * page does not jump when the scan finishes.
 */
function DetectingFrameworks({repoIdentifier}: {repoIdentifier: string}) {
  return (
    <Stack gap="lg" aria-busy="true">
      <Text bold>{t('Detected in the repo')}</Text>
      <Flex gap="md" wrap="wrap">
        <Placeholder width="88px" height="36px" />
        <Placeholder width="120px" height="36px" />
        <Placeholder width="96px" height="36px" />
      </Flex>
      <Flex align="center" gap="sm">
        <StatusIndicator variant="accent" />
        <Text variant="muted">{t('Looking for frameworks in %s', repoIdentifier)}</Text>
      </Flex>
    </Stack>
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
      return (
        <Text>{t('%s: %s detected', scan.repo.name, scan.detectedPlatforms.length)}</Text>
      );
    default:
      return null;
  }
}
