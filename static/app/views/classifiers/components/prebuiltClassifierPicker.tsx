import {motion} from 'motion/react';

import {Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {ToggleCard} from '@sentry/scraps/toggleCard';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import {usePrebuiltClassifiers} from 'sentry/views/classifiers/hooks/usePrebuiltClassifiers';
import type {ClassifierDataset, PrebuiltClassifier} from 'sentry/views/classifiers/types';
import {ONBOARDING_ENTER, ONBOARDING_STAGGER} from 'sentry/views/onboarding/animations';

interface PrebuiltClassifierPickerProps {
  dataset: ClassifierDataset;
  onSelect: (prebuilt: PrebuiltClassifier) => void;
  selectedKey: string | undefined;
}

export function PrebuiltClassifierPicker({
  dataset,
  onSelect,
  selectedKey,
}: PrebuiltClassifierPickerProps) {
  const {
    data: prebuiltClassifiers,
    isPending,
    isError,
    refetch,
  } = usePrebuiltClassifiers(dataset);

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError) {
    return (
      <LoadingError
        message={t('Error loading prebuilt classifiers')}
        onRetry={() => refetch()}
      />
    );
  }

  return (
    // Design prototype: cards match onboarding's selectable cards, with the
    // same grid, staggered entry and text styles, and no radio indicator.
    <MotionGrid
      {...ONBOARDING_STAGGER}
      role="radiogroup"
      aria-label={t('Classifier type')}
      columns={{xs: '1fr', md: 'repeat(2, minmax(0, 1fr))'}}
      gap="lg"
    >
      {prebuiltClassifiers.map(prebuilt => (
        <MotionToggleCard
          {...ONBOARDING_ENTER}
          key={prebuilt.key}
          variant="radio"
          name="prebuilt-classifier"
          checked={prebuilt.key === selectedKey}
          onChange={() => onSelect(prebuilt)}
        >
          <Stack height="100%" gap="md">
            <Text bold size="md">
              {prebuilt.name}
            </Text>
            <Text variant="muted" size="md" density="comfortable" textWrap="pretty">
              {prebuilt.description}
            </Text>
          </Stack>
        </MotionToggleCard>
      ))}
    </MotionGrid>
  );
}

const MotionGrid = motion.create(Grid);

const MotionToggleCard = motion.create(ToggleCard);
