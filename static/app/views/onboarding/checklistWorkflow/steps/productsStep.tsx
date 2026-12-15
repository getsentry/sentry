import {useState, type ComponentType} from 'react';
import styled from '@emotion/styled';
import type {SVGIconProps} from '@sentry/icons/svgIcon';
import {IconUser} from '@sentry/icons/user';

import {Button} from '@sentry/scraps/button';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {ToggleCard} from '@sentry/scraps/toggleCard';
import {Tooltip} from '@sentry/scraps/tooltip';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {isJavaScriptPlatform} from 'sentry/components/onboarding/gettingStartedDoc/utils';
import {t} from 'sentry/locale';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';
import {
  getProductInfo,
  type ChecklistProduct,
} from 'sentry/views/onboarding/checklistWorkflow/getPlatformProducts';

export function ProductsStep() {
  const {availableProducts} = useChecklistData();
  const {selections, submitProducts} = useChecklistSelections();
  // Ticks are a draft until submit, so they stay local instead of in the
  // selections context.
  const [checked, setChecked] = useState<ChecklistProduct[]>(
    () => selections.products ?? availableProducts
  );
  // The SDK sends user info unless told not to, so the box starts ticked.
  const [userInfo, setUserInfo] = useState(
    () => selections.dataCollection?.userInfo ?? true
  );
  const hasDataCollection = isJavaScriptPlatform(selections.platform);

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
      description={t(
        'For the next 14 days your organization is on an unlimited trial. Turn on every feature to collect data and see how it all connects, so debugging is faster.'
      )}
      footerEnd={
        <Button
          variant="primary"
          onClick={() =>
            submitProducts(
              availableProducts.filter(
                product =>
                  product === ProductSolution.ERROR_MONITORING ||
                  checked.includes(product)
              ),
              hasDataCollection ? {userInfo} : null
            )
          }
        >
          {t('Submit')}
        </Button>
      }
    >
      <Grid
        role="group"
        aria-label={t('Features')}
        columns={{zero: '1fr', md: 'repeat(2, minmax(0, 1fr))'}}
        gap="lg"
      >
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
              <ToggleCard
                variant="checkbox"
                checked={isRequired || checked.includes(product)}
                disabled={isRequired}
                onChange={event =>
                  setChecked(current =>
                    event.target.checked
                      ? [...current, product]
                      : current.filter(item => item !== product)
                  )
                }
              >
                <FeatureCardContent
                  icon={icon}
                  label={label}
                  description={description}
                  isLocked={isRequired}
                />
              </ToggleCard>
            </Tooltip>
          );
        })}
        {hasDataCollection ? (
          <ToggleCard
            variant="checkbox"
            checked={userInfo}
            onChange={event => setUserInfo(event.target.checked)}
          >
            <FeatureCardContent
              icon={IconUser}
              label={t('Send user info')}
              description={t(
                'IP address, user ID and similar, so you can see who each issue affects'
              )}
            />
          </ToggleCard>
        ) : null}
      </Grid>
    </ChecklistStep>
  );
}

function FeatureCardContent({
  description,
  icon: Icon,
  isLocked = false,
  label,
}: {
  description: string;
  icon: ComponentType<SVGIconProps>;
  label: string;
  /**
   * Ticked and cannot be changed.
   */
  isLocked?: boolean;
}) {
  return (
    <Stack gap="md">
      <Flex align="center" justify="between" gap="md">
        <Flex align="center" gap="md" minWidth={0}>
          <Flex flexShrink={0}>
            <Icon size="md" variant="secondary" aria-hidden />
          </Flex>
          <Text bold>{label}</Text>
        </Flex>
        {/* A disabled card that is ticked keeps the look of a ticked card, so
            only its checkbox shows that it cannot be changed. */}
        {isLocked ? (
          <LockedIndicator>
            <ToggleCard.Indicator />
          </LockedIndicator>
        ) : (
          <ToggleCard.Indicator />
        )}
      </Flex>
      <Text variant="muted" textWrap="pretty">
        {description}
      </Text>
    </Stack>
  );
}

const LockedIndicator = styled(Flex)`
  opacity: ${p => p.theme.tokens.interactive.disabled};
`;
