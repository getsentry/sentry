import type * as React from 'react';
import {createContext, useContext, useMemo} from 'react';
import styled from '@emotion/styled';

import {Separator, type SeparatorProps} from '@sentry/scraps/separator';

import type {ContainerElement} from './container';
import {Flex, type FlexProps, type FlexPropsWithRenderFunction} from './flex';
import {useResponsivePropValue} from './styles';

/** Stack accepts the same props as Flex and defaults to a column. */
export type StackProps<T extends ContainerElement = 'div'> = FlexProps<T>;

export type StackPropsWithRenderFunction<T extends ContainerElement = 'div'> =
  FlexPropsWithRenderFunction<T>;

const StackComponent = styled(
  ({direction = 'column', ...props}: React.ComponentProps<typeof Flex>) => {
    const directionContext = useMemo<StackDirectionContextValue>(
      () => ({direction}),
      [direction]
    );

    return (
      <StackDirectionContext.Provider value={directionContext}>
        <Flex {...props} direction={direction} />
      </StackDirectionContext.Provider>
    );
  }
)`` as typeof Flex;

function getOrientationFromDirection(
  direction: NonNullable<StackProps['direction']>
): 'horizontal' | 'vertical' {
  switch (direction) {
    case 'row':
    case 'row-reverse':
      return 'horizontal';
    case 'column':
    case 'column-reverse':
      return 'vertical';
    default:
      throw new TypeError('No Stack Direction was provided');
  }
}

interface StackDirectionContextValue {
  direction: NonNullable<StackProps['direction']>;
}

const StackDirectionContext = createContext<StackDirectionContextValue>({
  direction: 'row',
});

type StackSeparatorProps = Omit<SeparatorProps, 'orientation'>;

const StackSeparator = styled((props: StackSeparatorProps) => {
  const {direction} = useContext(StackDirectionContext);
  const responsiveDirection = useResponsivePropValue(direction);
  const orientation = getOrientationFromDirection(responsiveDirection);

  return (
    <Separator
      {...props}
      // A separator has the opposite orientation as the stack. If we are in
      // row orientation, the separator should be vertical and vice versa
      orientation={orientation === 'horizontal' ? 'vertical' : 'horizontal'}
      borderColor={props.borderColor ?? 'primary'}
    />
  );
})<StackSeparatorProps>``;

export const Stack = Object.assign(StackComponent, {Separator: StackSeparator});
