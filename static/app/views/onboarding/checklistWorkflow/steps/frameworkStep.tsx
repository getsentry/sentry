import {Fragment} from 'react';

import {Button} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {platforms} from 'sentry/data/platforms';
import {t} from 'sentry/locale';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {Loading} from 'sentry/views/onboarding/checklistWorkflow/checklistDebug';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';
import type {SelectedRepoScan} from 'sentry/views/onboarding/checklistWorkflow/useChecklistScmData';

// Deprecated platforms have no install docs to hand off to.
export const FRAMEWORKS = platforms.filter(platform => !platform.deprecated);

export function FrameworkStep() {
  const {scm, detectedPlatforms} = useChecklistData();
  const {selections, selectPlatform} = useChecklistSelections();
  const selectedFramework = FRAMEWORKS.find(p => p.id === selections.platform);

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
      {detectedPlatforms.length > 0 ? (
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

function RepoScanStatus({scan}: {scan: SelectedRepoScan}) {
  switch (scan.status) {
    case 'none':
      return <Text variant="muted">{t('No repo picked, so nothing was scanned.')}</Text>;
    case 'unsupported-provider':
      return (
        <Text>
          {t('%s is on a provider that does not support scanning.', scan.repo.name)}
        </Text>
      );
    case 'looking-up':
      return <Loading label={t('Finding %s in Sentry', scan.repo.name)} />;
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
    case 'scanning':
      return <Loading label={t('Scanning %s', scan.repo.name)} />;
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
