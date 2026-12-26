import type * as React from 'react';

import {useMedia} from '@sentry/scraps/useMedia';

import {PopoverSelect} from './popoverSelect';
import type {
  MenuConstraints,
  SelectOverloadProps,
  SelectProps,
  SelectVariantProps,
} from './props';
import {SheetSelect} from './sheetSelect';
import type {SelectValue} from './types';

export type {
  BaseSelectProps,
  ControlProps,
  CreatableControlProps,
  SelectOverloadProps,
} from './props';

// The first two overloads accept creatable={false}. Match it here first so onChange
// can rely on custom fields that a user-created option wouldn't have.
export function Select<TValue, TOption extends SelectValue<TValue> = SelectValue<TValue>>(
  props: SelectOverloadProps<TValue, TOption, false>
): React.JSX.Element;
export function Select<TValue, TOption extends SelectValue<TValue> = SelectValue<TValue>>(
  props: SelectOverloadProps<TValue, TOption, true>
): React.JSX.Element;
// Wrappers like AutomationBuilderSelect forward their props without checking
// creatable, so one overload must accept both cases together.
export function Select<TValue, TOption extends SelectValue<TValue> = SelectValue<TValue>>(
  props: SelectOverloadProps<TValue, TOption>
): React.JSX.Element;
// Parameters<typeof Select> reads the last overload. Expose the menu union
// so DistributedPick preserves the rule that explicit modes can't set isOpen.
// The earlier overloads handle option inference, so skip that work here.
export function Select<TValue, TOption extends SelectValue<TValue> = SelectValue<TValue>>(
  props: SelectVariantProps<TValue, NoInfer<TOption>> & MenuConstraints
): React.JSX.Element;
export function Select<TValue, TOption extends SelectValue<TValue>>(
  props: SelectProps<TValue, TOption>
) {
  // Touch devices show the options in a bottom sheet instead of a popover.
  const isTouch = useMedia('(pointer: coarse)');
  const showsSheet = isTouch && props.mode === undefined;
  return showsSheet ? (
    <SheetSelect<TValue, TOption> {...props} />
  ) : (
    <PopoverSelect<TValue, TOption> {...props} />
  );
}
