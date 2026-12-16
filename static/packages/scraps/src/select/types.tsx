import type * as React from 'react';
import type {CSSObject} from '@emotion/react';

import type {SelectValue} from '@sentry/scraps/menu';

export type {SelectValue} from '@sentry/scraps/menu';

/**
 * OptionLabel receives entries from `options` and can use their custom fields.
 * With `creatable`, Value and MultiValueLabel can also receive an option built
 * from the user's input with only a label and value.
 */
export interface SelectComponents<
  TMenuOption extends SelectValue<unknown> = SelectValue<unknown>,
  TSelectedOption extends SelectValue<unknown> = TMenuOption,
> {
  MultiValueLabel?: React.ComponentType<{
    children: React.ReactNode;
    option: TSelectedOption;
  }>;
  OptionLabel?: React.ComponentType<{option: TMenuOption}>;
  Value?: React.ComponentType<{option: TSelectedOption}>;
}

export type SelectOptions<TOption> = ReadonlyArray<
  TOption | {options: readonly TOption[]; label?: React.ReactNode}
>;

type NonArray<T> = T extends readonly unknown[] ? never : T;

interface SingleUnclearableSelectProps<TValue, TSelection> {
  onChange: (value: NonArray<TSelection>) => void;
  value: NonArray<TValue> | null;
  clearable?: false;
  multiple?: false;
}

interface SingleClearableSelectProps<TValue, TSelection> {
  clearable: true;
  onChange: (value: NonArray<TSelection> | null) => void;
  value: NonArray<TValue> | null;
  multiple?: false;
}

interface MultipleSelectProps<TValue, TSelection> {
  multiple: true;
  onChange: (value: TSelection[]) => void;
  value: TValue[];
  clearable?: boolean;
}

/**
 * Shared selection rules for selects and form fields. Core Select returns option
 * objects; form fields return raw values, so the callback payload is configurable.
 */
export type SelectSelectionProps<TValue, TSelection = TValue> =
  | SingleUnclearableSelectProps<TValue, TSelection>
  | SingleClearableSelectProps<TValue, TSelection>
  | MultipleSelectProps<TValue, TSelection>;

/** The supported imperative operations on a select. */
export interface SelectHandle {
  blur: () => void;
  focus: () => void;
}

interface SelectStyleState {
  isDisabled?: boolean;
  isSelected?: boolean;
}

type SelectStyleSlot =
  | 'container'
  | 'control'
  | 'input'
  | 'menu'
  | 'menuPortal'
  | 'multiValue'
  | 'multiValueLabel'
  | 'multiValueRemove'
  | 'option'
  | 'placeholder'
  | 'singleValue';

type SelectStyleSlotState<Slot extends SelectStyleSlot, TOption> = Slot extends
  | 'option'
  | 'singleValue'
  | 'multiValue'
  | 'multiValueLabel'
  | 'multiValueRemove'
  ? SelectStyleState & {data: TOption}
  : Slot extends 'control' | 'container'
    ? Pick<SelectStyleState, 'isDisabled'>
    : unknown;

/** Style overrides receive CSS and selection state, without implementation components. */
export type StylesConfig<
  TValue = unknown,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
> = {
  [Slot in SelectStyleSlot]?: (
    base: CSSObject,
    state: SelectStyleSlotState<Slot, TOption>
  ) => CSSObject;
};

export function applyStyleSlot<
  TValue,
  TOption extends SelectValue<TValue>,
  Slot extends SelectStyleSlot,
>(
  styles: StylesConfig<TValue, TOption> | undefined,
  slot: Slot,
  base: CSSObject,
  state: SelectStyleSlotState<NoInfer<Slot>, NoInfer<TOption>>
): CSSObject {
  return styles?.[slot]?.(base, state) ?? base;
}
