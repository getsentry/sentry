import type * as React from 'react';

import {useMedia} from '@sentry/scraps/useMedia';

import {PopoverSelect} from './popoverSelect';
import type {ControlProps, CreatableControlProps, SelectProps} from './props';
import {SheetSelect} from './sheetSelect';
import type {SelectValue} from './types';

export type {BaseSelectProps, ControlProps, CreatableControlProps} from './props';

export function Select<TValue, TOption extends SelectValue<TValue> = SelectValue<TValue>>(
  props: ControlProps<TValue, TOption>
): React.JSX.Element;
export function Select<TValue, TOption extends SelectValue<TValue> = SelectValue<TValue>>(
  props: CreatableControlProps<TValue, TOption>
): React.JSX.Element;
export function Select<TValue, TOption extends SelectValue<TValue> = SelectValue<TValue>>(
  props: ControlProps<TValue, TOption> | CreatableControlProps<TValue, TOption>
): React.JSX.Element;
export function Select<TValue, TOption extends SelectValue<TValue>>(
  props: SelectProps<TValue, TOption>
) {
  // Touch devices show the options in a bottom sheet instead of a popover.
  // Inline options and a select that never opens keep the editable input.
  const isTouch = useMedia('(pointer: coarse)');
  const showsSheet = isTouch && props.mode !== 'inline' && props.isOpen !== false;
  return showsSheet ? (
    <SheetSelect<TValue, TOption> {...props} />
  ) : (
    <PopoverSelect<TValue, TOption> {...props} />
  );
}
