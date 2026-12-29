import {Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {ToggleCard} from '@sentry/scraps/toggleCard';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import {usePrebuiltClassifiers} from 'sentry/views/classifiers/hooks/usePrebuiltClassifiers';
import type {ClassifierDataset, PrebuiltClassifier} from 'sentry/views/classifiers/types';
import {useCustomClassifiersEnabled} from 'sentry/views/classifiers/utils';

interface ClassifierPickerProps {
  'aria-labelledby': string;
  dataset: ClassifierDataset;
  isCustom: boolean;
  onSelectCustom: () => void;
  onSelectPrebuilt: (prebuilt: PrebuiltClassifier) => void;
  selectedKey: string | undefined;
}

export function ClassifierPicker({
  'aria-labelledby': ariaLabelledBy,
  dataset,
  isCustom,
  onSelectCustom,
  onSelectPrebuilt,
  selectedKey,
}: ClassifierPickerProps) {
  const hasCustomClassifiers = useCustomClassifiersEnabled();
  const {
    data: prebuiltClassifiers,
    isPending,
    isError,
    refetch,
  } = usePrebuiltClassifiers(dataset);

  if (isPending) {
    return <LoadingIndicator />;
  }

  return (
    <Stack gap="lg">
      {isError && (
        <LoadingError
          message={t('Error loading prebuilt classifiers')}
          onRetry={() => refetch()}
        />
      )}
      <Grid
        role="radiogroup"
        aria-labelledby={ariaLabelledBy}
        columns={{xs: '1fr', md: 'repeat(3, minmax(0, 1fr))'}}
        gap="lg"
      >
        {prebuiltClassifiers?.map(prebuilt => (
          <ToggleCard
            key={prebuilt.key}
            variant="radio"
            name="classifier"
            padding="lg xl"
            checked={prebuilt.key === selectedKey}
            onChange={() => onSelectPrebuilt(prebuilt)}
          >
            <Stack gap="sm">
              <Text bold size="md">
                {prebuilt.name}
              </Text>
              <Text variant="muted">{prebuilt.description}</Text>
            </Stack>
          </ToggleCard>
        ))}
        {hasCustomClassifiers && (
          <ToggleCard
            variant="radio"
            name="classifier"
            padding="lg xl"
            checked={isCustom}
            onChange={onSelectCustom}
          >
            <Stack gap="sm">
              <Text bold size="md">
                {t('Custom classifier')}
              </Text>
              <Text variant="muted">{t('Write your own prompt.')}</Text>
            </Stack>
          </ToggleCard>
        )}
      </Grid>
    </Stack>
  );
}
