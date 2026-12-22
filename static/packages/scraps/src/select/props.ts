import type * as React from 'react';

import type {MaxMenuWidth} from '@sentry/scraps/menu';
import type {FormSize} from '@sentry/scraps/theme';

import type {
  SelectComponents,
  SelectHandle,
  SelectOptions,
  SelectSelectionProps,
  SelectValue,
  StylesConfig,
} from './types';

type SharedSelectProps<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
  TSelectedOption extends SelectValue<TValue | string> = TOption,
> = {
  // When value is null, infer TValue from each option's value field.
  options: SelectOptions<TOption & {value: TValue}>;
  'aria-describedby'?: string;
  'aria-invalid'?: boolean;
  'aria-label'?: string;
  'aria-labelledby'?: string;
  autoFocus?: boolean;
  /** Blur after selection. Defaults to true for single selects, false for multiple. The bottom sheet ignores this prop. */
  blurInputOnSelect?: boolean;
  className?: string;
  /** Customize content while Select retains input, option, and chip behavior. */
  components?: SelectComponents<TOption, TSelectedOption>;
  /** Allow values that are not in `options`. */
  creatable?: boolean;
  disabled?: boolean;
  /** Set to null to hide the dropdown indicator. */
  dropdownIndicator?: React.ReactNode;
  filterOption?: ((option: TOption, input: string) => boolean) | null;
  formatCreateLabel?: (input: string) => React.ReactNode;
  /** ID of the native input, for association with a label. */
  id?: string;
  /** Ref to the control input. For a bottom sheet, this is the button that opens it. */
  inputRef?: React.Ref<HTMLInputElement>;
  inputValue?: string;
  isInsideModal?: boolean;
  /** Compare object values. Values are compared with === by default. */
  isValueEqual?: (a: TValue, b: TValue) => boolean;
  /** Centered content inside the control, before the selected value and input. */
  leadingItems?: React.ReactNode;
  loading?: boolean;
  loadingMessage?: () => React.ReactNode;
  maxMenuHeight?: number;
  maxMenuWidth?: MaxMenuWidth;
  /** Align the menu with the start or end edge of the control. Defaults to start. */
  menuAlign?: 'start' | 'end';
  minMenuHeight?: number;
  name?: string;
  noOptionsMessage?: (state: {inputValue: string}) => React.ReactNode;
  /**
   * Called when focus leaves the input or moves out of the open menu.
   * On touch devices, it runs when focus leaves the trigger. Closing the bottom
   * sheet without a choice cancels and clears the typed text before that.
   */
  onBlur?: React.FocusEventHandler<HTMLInputElement | HTMLDivElement>;
  onCreateOption?: (input: string) => void;
  onFocus?: React.FocusEventHandler<HTMLInputElement>;
  /** Search text changes, including resets after selection, blur, or menu close. */
  onInputChange?: (input: string, reason: 'input' | 'reset') => void;
  onKeyDown?: React.KeyboardEventHandler<HTMLElement>;
  onOpenChange?: (isOpen: boolean) => void;
  /** Open the popover on click. The bottom sheet ignores this prop. */
  openMenuOnClick?: boolean;
  placeholder?: React.ReactNode;
  ref?: React.Ref<SelectHandle>;
  showCreateOptionIcon?: boolean;
  showDividers?: boolean;
  size?: FormSize;
  styles?: StylesConfig<NoInfer<TValue | string>, NoInfer<TSelectedOption>>;
  tabIndex?: number;
  /** Content beside the clear button and dropdown indicator. Each item is centered in a slot at least 24px wide. */
  trailingItems?: React.ReactNode;
  /** Virtualize when the number of options, including grouped options, exceeds this threshold. Defaults to 150. */
  virtualizeThreshold?: number;
};

export type MenuConstraints = (
  | {
      /**
       * Omit `mode` for a bottom sheet on devices with a coarse primary pointer and a popover elsewhere.
       * `inline` keeps the options visible below the control whenever it is enabled.
       * `closed` never shows the options, for a text input that adds chips.
       * Both keep the editable input on touch devices instead of opening a bottom sheet.
       */
      mode: 'inline' | 'closed';
      isOpen?: never;
    }
  | {
      /** Controlled menu state. */
      isOpen?: boolean;
      mode?: never;
    }
) &
  (
    | {openMenuOnFocus?: never; searchable?: boolean}
    | {
        searchable: true;
        /** Open the menu when the search input gets focus. */
        openMenuOnFocus?: boolean;
      }
  ) &
  (
    | {
        /** Content after the options in an inline menu, outside the scroll container. */
        menuFooter?: React.ReactNode;
        menuPortalTarget?: null;
      }
    | {menuFooter?: never; menuPortalTarget?: HTMLElement | null}
  );

export type BaseSelectProps<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
  TSelectedOption extends SelectValue<TValue | string> = TOption,
> = SharedSelectProps<TValue, TOption, TSelectedOption> & MenuConstraints;

type DisabledSelectionProps<Props extends {onChange: unknown}> = Props extends unknown
  ? Omit<Props, 'onChange'> & {disabled: true; onChange?: Props['onChange']}
  : never;

type SuppliedOrCreatedOption<TValue, TOption> = TOption | SelectValue<TValue | string>;

type SelectionProps<
  TValue,
  TOption extends SelectValue<TValue>,
  TSelectedOption extends SelectValue<TValue | string> = TOption,
> = SharedSelectProps<TValue, TOption, TSelectedOption> &
  (
    | SelectSelectionProps<TValue, TSelectedOption>
    | DisabledSelectionProps<SelectSelectionProps<TValue, TSelectedOption>>
  );

export type SelectVariantProps<
  TValue,
  TOption extends SelectValue<TValue>,
  TCreatable extends boolean = boolean,
> = TCreatable extends true
  ? SelectionProps<TValue, TOption, SuppliedOrCreatedOption<TValue, TOption>> & {
      creatable: boolean | undefined;
    }
  : SelectionProps<TValue, TOption> & {creatable?: false};

export type ControlProps<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
> = SelectVariantProps<TValue, TOption, false> & MenuConstraints;

export type CreatableControlProps<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
> = SelectVariantProps<TValue, TOption, true> & MenuConstraints;

/**
 * Props for Select and wrappers that infer the option type from JSX.
 * NoInfer lets TypeScript check the menu constraints without pairing every
 * menu variant with every selection variant during option inference.
 */
export type SelectOverloadProps<
  TValue,
  TOption extends SelectValue<TValue>,
  TCreatable extends boolean = boolean,
> = SelectVariantProps<TValue, TOption, TCreatable> & NoInfer<MenuConstraints>;

/** The props that the popover and sheet implementations receive. */
export type SelectProps<
  TValue,
  TOption extends SelectValue<TValue>,
> = NoInfer<MenuConstraints> &
  SelectionProps<TValue, TOption, SuppliedOrCreatedOption<TValue, TOption>>;
