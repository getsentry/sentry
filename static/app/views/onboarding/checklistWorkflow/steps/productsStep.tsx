import type {ComponentType} from 'react';
import styled from '@emotion/styled';
import type {SVGIconProps} from '@sentry/icons/svgIcon';
import {IconUser} from '@sentry/icons/user';

import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Switch} from '@sentry/scraps/switch';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {isJavaScriptPlatform} from 'sentry/components/onboarding/gettingStartedDoc/utils';
import {t} from 'sentry/locale';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';
import {getProductInfo} from 'sentry/views/onboarding/checklistWorkflow/getPlatformProducts';

export function ProductsStep() {
  const {availableProducts} = useChecklistData();
  const {selections, setProducts, submitProducts} = useChecklistSelections();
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
      <ChecklistStep title={t('Choose features')}>
        <Text variant="muted">{t('Pick a framework first.')}</Text>
      </ChecklistStep>
    );
  }

  return (
    <ChecklistStep
      title={t('Choose features')}
      footerEnd={
        <Button
          variant="primary"
          onClick={() => submitProducts(checked, dataCollection(userInfo))}
        >
          {t('Continue')}
        </Button>
      }
    >
      <Stack role="group" aria-label={t('Features')} gap="md">
        {availableProducts.map(product => {
          // Errors are what every install sets up.
          const isRequired = product === ProductSolution.ERROR_MONITORING;
          const {description, icon, label} = getProductInfo(product);
          return (
            <Tooltip
              key={product}
              title={t('Errors are always included')}
              disabled={!isRequired}
              delay={500}
              skipWrapper
            >
              <FeatureRow
                icon={icon}
                label={label}
                description={description}
                checked={isRequired || checked.includes(product)}
                isLocked={isRequired}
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
            </Tooltip>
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
      </Stack>
    </ChecklistStep>
  );
}

interface FeatureRowProps {
  checked: boolean;
  description: string;
  icon: ComponentType<SVGIconProps>;
  label: string;
  onChange: (isOn: boolean) => void;
  /**
   * On and cannot be turned off.
   */
  isLocked?: boolean;
}

/**
 * One feature: what it is, and a switch to turn it on. The whole row is the
 * switch's label, so a click anywhere on it flips the switch.
 */
function FeatureRow({
  checked,
  description,
  icon: Icon,
  isLocked = false,
  label,
  onChange,
}: FeatureRowProps) {
  return (
    <Flex
      as="label"
      align="start"
      justify="between"
      gap="lg"
      padding="lg"
      borderColor="primary"
      radius="md"
      cursor="pointer"
    >
      <Flex align="start" gap="md" minWidth="0">
        {/* One text line high, so the icon stays beside the label. */}
        <Flex align="center" flexShrink={0} height="1lh">
          <Icon size="sm" variant="secondary" aria-hidden />
        </Flex>
        <Stack gap="xs" minWidth="0">
          <Text bold>{label}</Text>
          <Text variant="muted" bold={false} textWrap="pretty">
            {description}
          </Text>
        </Stack>
      </Flex>
      {/* A locked switch stays focusable, so screen readers still find it and
          hear that it cannot be changed. It looks disabled, and clicks do
          nothing. */}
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
    </Flex>
  );
}

const SwitchSlot = styled(Flex)`
  &[data-locked='true'] {
    opacity: ${p => p.theme.tokens.interactive.disabled};
  }
`;
