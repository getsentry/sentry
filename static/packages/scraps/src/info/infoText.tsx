import {useState} from 'react';
import styled from '@emotion/styled';
import type {DistributedOmit} from 'type-fest';

import {Text, type TextProps} from '@sentry/scraps/text';
import {Tooltip, type TooltipProps, type TooltipTitleProps} from '@sentry/scraps/tooltip';

import {getTooltipKind, splitTooltipTitle} from '../tooltip/tooltipTitle';

type InfoTextBaseProps<T extends 'span' | 'p' | 'label' | 'div' | 'time'> =
  DistributedOmit<TextProps<T>, 'title' | 'variant' | 'underline'> & {
    /** Accessible name of the text that opens the overlay. */
    triggerLabel?: string;
    variant?: TooltipProps['underlineColor'];
  } & TooltipTitleProps &
    Pick<TooltipProps, 'position' | 'maxWidth' | 'delay'>;

export type InfoTextProps<T extends 'span' | 'p' | 'label' | 'div' | 'time'> =
  | (InfoTextBaseProps<T> & {mode?: undefined})
  | (DistributedOmit<InfoTextBaseProps<T>, 'display' | 'wrap'> & {mode: 'overflowOnly'});

export function InfoText<T extends 'span' | 'p' | 'label' | 'div' | 'time' = 'span'>(
  props: InfoTextProps<T>
) {
  const {tooltipProps, rest} = splitTooltipTitle(props);
  const {children, position, maxWidth, delay, mode, triggerLabel, ...textProps} = rest;
  const isOverflowOnly = mode === 'overflowOnly';
  const [isOverflowing, setIsOverflowing] = useState(false);
  // Text's ellipsis props are mutually exclusive with display and wrap.
  const textPropsWithMode = {
    ...textProps,
    'aria-label': triggerLabel,
    ...(isOverflowOnly ? {ellipsis: true as const} : {}),
  } as TextProps<T>;

  if (getTooltipKind(tooltipProps.title) === 'none') {
    return <Text {...textPropsWithMode}>{children}</Text>;
  }
  return (
    <Tooltip
      {...tooltipProps}
      position={position}
      maxWidth={maxWidth}
      delay={delay}
      showOnlyOnOverflow={isOverflowOnly}
      onOverflowChange={isOverflowOnly ? setIsOverflowing : undefined}
      skipWrapper
      showUnderline={!isOverflowOnly}
      underlineColor={textProps.variant}
    >
      <StyledText
        {...textPropsWithMode}
        tabIndex={isOverflowOnly && !isOverflowing ? undefined : 0}
      >
        {children}
      </StyledText>
    </Tooltip>
  );
}

const StyledText = styled(Text)`
  outline: none;

  &:focus-visible {
    ${p => p.theme.focusRing()}
  }
`;
