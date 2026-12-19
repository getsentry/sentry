import type {ComponentType} from 'react';
import styled from '@emotion/styled';
import {IconClock} from '@sentry/icons/clock';
import type {SVGIconProps} from '@sentry/icons/svgIcon';
import {IconUser} from '@sentry/icons/user';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {DisabledTip} from '@sentry/scraps/info';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Switch} from '@sentry/scraps/switch';
import {Text} from '@sentry/scraps/text';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {isJavaScriptPlatform} from 'sentry/components/onboarding/gettingStartedDoc/utils';
import {useScmFeatureMeta} from 'sentry/components/onboarding/scm/useScmFeatureMeta';
import {t, tct, tn} from 'sentry/locale';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';
import {getProductInfo} from 'sentry/views/onboarding/checklistWorkflow/getPlatformProducts';
import {useBusinessTrialDaysLeft} from 'sentry/views/onboarding/checklistWorkflow/useBusinessTrialDaysLeft';

export function ProductsStep() {
  const {availableProducts} = useChecklistData();
  const {selections, setProducts, submitProducts} = useChecklistSelections();
  const featureMeta = useScmFeatureMeta();
  // Every feature is on until one is turned off. Errors are always on.
  const checked = availableProducts.filter(
    product =>
      product === ProductSolution.ERROR_MONITORING ||
      (selections.products ?? availableProducts).includes(product)
  );
  // The SDK sends user info unless told not to, so the switch starts on.
  const userInfo = selections.dataCollection?.userInfo ?? true;
  const hasDataCollection = isJavaScriptPlatform(selections.platform);
  const dataCollection = (isOn: boolean) => (hasDataCollection ? {userInfo: isOn} : null);

  if (availableProducts.length === 0) {
    return (
      <ChecklistStep title={t('What do you want to monitor?')}>
        <Text variant="muted">{t('Pick a framework first.')}</Text>
      </ChecklistStep>
    );
  }

  return (
    <ChecklistStep
      title={t('What do you want to monitor?')}
      footerEnd={
        <Button
          variant="primary"
          onClick={() => submitProducts(checked, dataCollection(userInfo))}
        >
          {t('Continue')}
        </Button>
      }
      // Up to three columns, as wide as the page allows.
      wide={
        <Grid
          role="group"
          aria-label={t('Features')}
          columns="repeat(auto-fill, minmax(min(100%, 280px), 1fr))"
          gap="xl"
        >
          {availableProducts.map(product => {
            // Errors are what every install sets up.
            const isRequired = product === ProductSolution.ERROR_MONITORING;
            const {description, icon, label} = getProductInfo(product);
            // How much the free plan includes. User Feedback has no limit.
            const volume =
              product === 'user-feedback' || featureMeta.isLoading
                ? null
                : (featureMeta.meta[product]?.volume ?? null);
            return (
              <FeatureRow
                key={product}
                icon={icon}
                label={label}
                description={description}
                volume={volume}
                checked={isRequired || checked.includes(product)}
                lockedReason={isRequired ? t('Errors are always included') : undefined}
                onChange={isOn =>
                  setProducts(
                    isOn
                      ? availableProducts.filter(
                          item => item === product || checked.includes(item)
                        )
                      : checked.filter(item => item !== product),
                    dataCollection(userInfo)
                  )
                }
              />
            );
          })}
          {hasDataCollection ? (
            <FeatureRow
              icon={IconUser}
              label={t('Send user info')}
              description={t(
                'IP address, user ID and similar, so you can see who each issue affects'
              )}
              checked={userInfo}
              onChange={isOn => setProducts(checked, dataCollection(isOn))}
            />
          ) : null}
        </Grid>
      }
    >
      <TrialNote />
    </ChecklistStep>
  );
}

/**
 * How long the business trial's unlimited usage lasts, so turning everything
 * on is free for now. Nothing shows without a trial.
 */
function TrialNote() {
  const daysLeft = useBusinessTrialDaysLeft();
  if (daysLeft === null) {
    return null;
  }

  return (
    <Flex align="start" gap="md" padding="lg" radius="md" background="secondary">
      {/* One text line high, so the icon stays beside the first line. */}
      <Flex align="center" flexShrink={0} height="1lh">
        <IconClock size="sm" variant="accent" aria-hidden />
      </Flex>
      <Text textWrap="pretty">
        {daysLeft === 0
          ? t(
              'Today is the last day of unlimited usage on your trial. After that, free plan limits apply.'
            )
          : tct(
              'You have [days] of unlimited usage left on your trial. After that, free plan limits apply.',
              {days: <Text bold>{tn('%s day', '%s days', daysLeft)}</Text>}
            )}
      </Text>
    </Flex>
  );
}

interface FeatureRowProps {
  checked: boolean;
  description: string;
  icon: ComponentType<SVGIconProps>;
  label: string;
  onChange: (isOn: boolean) => void;
  /**
   * Why the feature is on and cannot be turned off.
   */
  lockedReason?: string;
  /**
   * How much the free plan includes, for features with a limit.
   */
  volume?: string | null;
}

/**
 * One feature: what it is, and a switch to turn it on. The whole row is the
 * switch's label, so a click anywhere on it flips the switch.
 */
function FeatureRow({
  checked,
  description,
  icon: Icon,
  label,
  lockedReason,
  onChange,
  volume,
}: FeatureRowProps) {
  const isLocked = lockedReason !== undefined;
  return (
    <Flex
      as="label"
      align="start"
      justify="between"
      gap="lg"
      padding="lg"
      borderColor="primary"
      background="primary"
      radius="md"
      cursor="pointer"
    >
      <Flex align="start" gap="md" minWidth="0">
        {/* One line of the label high, so the icon stays beside it. */}
        <Text as="div" size="md">
          <Flex align="center" flexShrink={0} height="1lh">
            {/* As tall as the md text beside it. */}
            <Icon size="sm" variant="secondary" aria-hidden />
          </Flex>
        </Text>
        {/* A little lower, so the bold label looks centred on the icon. */}
        <Stack gap="xs" minWidth="0" paddingTop="2xs">
          <Flex align="center" gap="xs">
            <Text size="md" bold>
              {label}
            </Text>
            {isLocked ? <DisabledTip title={lockedReason} size="xs" /> : null}
          </Flex>
          <Text size="md" variant="muted" bold={false} textWrap="pretty">
            {description}
          </Text>
          {volume ? (
            <Flex paddingTop="xs">
              <Tag variant="muted">{volume}</Tag>
            </Flex>
          ) : null}
        </Stack>
      </Flex>
      {/* A locked switch stays focusable, so screen readers still find it and
          hear that it cannot be changed. It looks disabled, and clicks do
          nothing. */}
      <Text as="div" size="md">
        <SwitchSlot align="center" flexShrink={0} height="1lh" data-locked={isLocked}>
          <Switch
            checked={checked}
            aria-disabled={isLocked || undefined}
            onChange={event => {
              if (!isLocked) {
                onChange(event.target.checked);
              }
            }}
          />
        </SwitchSlot>
      </Text>
    </Flex>
  );
}

const SwitchSlot = styled(Flex)`
  &[data-locked='true'] {
    opacity: ${p => p.theme.tokens.interactive.disabled};
  }
`;
