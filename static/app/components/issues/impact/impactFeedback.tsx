import {useEffect, useState} from 'react';
import {IconThumb} from '@sentry/icons/thumb';
import {captureFeedback} from '@sentry/react';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {IMPACT_LEVELS, type Group, type ImpactAssessment} from 'sentry/types/group';
import {useSyncedLocalStorageState} from 'sentry/utils/useSyncedLocalStorageState';

import {ImpactIcon} from './impactIcon';
import {getImpactLevelLabel} from './utils';

const correctionSchema = z.object({
  correctedLevel: z.enum(IMPACT_LEVELS).nullable(),
  note: z.string().trim().min(1),
});

type Correction = z.output<typeof correctionSchema>;

/**
 * Lets users mark an assessment as right or wrong, with the level it should have had.
 * Sent as user feedback, for building evals, does not mutate the existing impact assessment.
 */
export function ImpactFeedback({
  impact,
  group,
  onCorrectingChange,
}: {
  group: Group;
  impact: ImpactAssessment;
  onCorrectingChange?: (isCorrecting: boolean) => void;
}) {
  const {level, score, runUuid, promptVersion, sourceEventId} = impact;
  // Shared by every surface showing this assessment, so it's only asked once.
  const [submitted, setSubmitted] = useSyncedLocalStorageState(
    `impact-assessment-feedback:${group.id}:${runUuid ?? sourceEventId}`,
    false
  );
  const [isCorrecting, setIsCorrecting] = useState(false);

  const updateCorrecting = (value: boolean) => {
    setIsCorrecting(value);
    onCorrectingChange?.(value);
  };

  // Another surface may submit while this one is mid-correction.
  useEffect(() => {
    if (submitted) {
      onCorrectingChange?.(false);
    }
  }, [submitted, onCorrectingChange]);

  const submit = (correction?: Correction) => {
    const assessed = `${level} ${score}`;
    const message = correction
      ? `${
          correction.correctedLevel
            ? `Should be ${correction.correctedLevel} (was ${assessed}).`
            : `Level unchanged (${assessed}).`
        } ${correction.note}`
      : `Impact assessment is correct: ${assessed}.`;
    captureFeedback({
      message,
      source: 'impact_assessment.correction',
      tags: {
        'feedback.source': 'impact_assessment.correction',
        'feedback.owner': 'issues',
        'impact.verdict': correction ? 'negative' : 'positive',
        'impact.level': level,
        'impact.score': score,
        'impact.corrected_level': correction?.correctedLevel ?? null,
        'impact.run_uuid': runUuid,
        'impact.prompt_version': promptVersion,
        group_id: group.id,
      },
    });
    setSubmitted(true);
    updateCorrecting(false);
  };

  if (submitted) {
    return (
      <Flex gap="xs" wrap="wrap" align="center">
        <Text size="sm" variant="muted">
          {t('Thanks for the feedback!')}
        </Text>
      </Flex>
    );
  }

  if (!isCorrecting) {
    return (
      <Flex gap="xs" wrap="wrap" align="center">
        <Text size="sm" variant="muted">
          {t('Is this assessment correct?')}
        </Text>
        <Button
          size="xs"
          variant="transparent"
          icon={<IconThumb />}
          aria-label={t('Yes, this assessment is correct')}
          onClick={() => submit()}
        />
        <Button
          size="xs"
          variant="transparent"
          icon={<IconThumb direction="down" />}
          aria-label={t('No, this assessment is incorrect')}
          onClick={() => updateCorrecting(true)}
        />
      </Flex>
    );
  }

  return <CorrectionForm onSubmit={submit} onCancel={() => updateCorrecting(false)} />;
}

function CorrectionForm({
  onSubmit,
  onCancel,
}: {
  onCancel: () => void;
  onSubmit: (correction: Correction) => void;
}) {
  const defaultValues: z.input<typeof correctionSchema> = {
    correctedLevel: null,
    note: '',
  };
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: correctionSchema},
    onSubmit: ({value}) => onSubmit(correctionSchema.parse(value)),
  });

  return (
    <form.AppForm form={form}>
      <Stack gap="sm" align="start">
        <form.AppField name="correctedLevel">
          {field => (
            <field.CompactSelect
              size="xs"
              value={field.state.value}
              onChange={field.handleChange}
              options={IMPACT_LEVELS.map(value => ({
                value,
                label: getImpactLevelLabel(value),
                leadingItems: <ImpactIcon size="xs" level={value} />,
              }))}
              trigger={triggerProps => (
                <OverlayTrigger.Button
                  {...triggerProps}
                  size="xs"
                  icon={
                    field.state.value ? (
                      <ImpactIcon level={field.state.value} />
                    ) : undefined
                  }
                >
                  {field.state.value
                    ? tct('Should be [level]', {
                        level: getImpactLevelLabel(field.state.value),
                      })
                    : t('What should the level be?')}
                </OverlayTrigger.Button>
              )}
            />
          )}
        </form.AppField>
        <Container width="100%">
          <form.AppField name="note">
            {field => (
              <field.TextArea
                size="xs"
                autosize
                rows={2}
                maxLength={1000}
                value={field.state.value}
                onChange={field.handleChange}
                required
                placeholder={t('What did the assessment get wrong?')}
                aria-label={t('What did the assessment get wrong?')}
              />
            )}
          </form.AppField>
        </Container>
        <Flex gap="sm" justify="end" width="100%">
          <Button size="xs" onClick={onCancel}>
            {t('Cancel')}
          </Button>
          <form.Subscribe selector={state => !state.values.note.trim()}>
            {isEmpty => (
              <form.SubmitButton size="xs" disabled={isEmpty}>
                {t('Send')}
              </form.SubmitButton>
            )}
          </form.Subscribe>
        </Flex>
      </Stack>
    </form.AppForm>
  );
}
