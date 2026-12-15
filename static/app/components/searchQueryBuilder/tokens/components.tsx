import type {DOMAttributes} from 'react';
import type {FocusableElement} from '@react-types/shared';

import type {ChipDismissRenderProps, ChipSectionRenderProps} from '@sentry/scraps/chip';
import {Flex, type FlexProps} from '@sentry/scraps/layout';

type BaseGridCellProps = FlexProps & DOMAttributes<FocusableElement>;

export function BaseGridCell({children, ...props}: BaseGridCellProps) {
  return (
    <Flex align="stretch" position="relative" {...props}>
      {children}
    </Flex>
  );
}

/**
 * Renders a Chip section as a grid cell, so the cell is the section's styled box
 * and the token's own control sits inside it.
 */
export function renderGridCell(
  gridCellProps: DOMAttributes<FocusableElement>,
  content: React.ReactNode
) {
  return function GridCellSection({
    children: _sectionText,
    ...sectionProps
  }: ChipSectionRenderProps | ChipDismissRenderProps) {
    return (
      <BaseGridCell {...gridCellProps} {...sectionProps}>
        {content}
      </BaseGridCell>
    );
  };
}
