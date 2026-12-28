import type * as React from 'react';
import styled from '@emotion/styled';
import {IconInfo} from '@sentry/icons/info';
import {IconLock} from '@sentry/icons/lock';
import type {SVGIconProps} from '@sentry/icons/svgIcon';

import {Tooltip, type TooltipProps, type TooltipTitleProps} from '@sentry/scraps/tooltip';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import {splitTooltipTitle} from '../tooltip/tooltipTitle';

type InfoTooltipProps = SVGIconProps &
  TooltipTitleProps & {position?: TooltipProps['position']};

function IconWithTooltip(
  props: InfoTooltipProps & {icon: React.ComponentType<SVGIconProps>; iconLabel: string}
) {
  const {tooltipProps, rest} = splitTooltipTitle(props);
  const {position, icon: Icon, iconLabel, ...iconProps} = rest;
  return (
    <Tooltip {...tooltipProps} skipWrapper position={position}>
      <StyledIconWrapper tabIndex={0} role="img" aria-label={iconLabel}>
        <Icon {...iconProps} aria-hidden />
      </StyledIconWrapper>
    </Tooltip>
  );
}

const StyledIconWrapper = styled('span')`
  display: inline-flex;
  border-radius: 50%;
  outline: none;

  &:focus-visible {
    ${p => p.theme.focusRing()}
  }
`;

export function InfoTip({variant = 'primary', ...props}: InfoTooltipProps) {
  const {t} = useTranslation();

  return (
    <IconWithTooltip
      {...props}
      variant={variant}
      icon={IconInfo}
      iconLabel={t('More information')}
    />
  );
}

function LockIcon(props: SVGIconProps) {
  return <IconLock locked {...props} />;
}

export function DisabledTip(props: InfoTooltipProps) {
  const {t} = useTranslation();

  return <IconWithTooltip {...props} icon={LockIcon} iconLabel={t('Disabled')} />;
}
