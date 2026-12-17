import {Fragment} from 'react';
import type {DistributedPick} from 'type-fest';

import {openConfirmModal} from '@sentry/scraps/confirm';
import type {BaseSelectProps, ControlProps, SelectValue} from '@sentry/scraps/select';
import {Select} from '@sentry/scraps/select';
import {Tooltip} from '@sentry/scraps/tooltip';

import {FormField} from 'sentry/components/forms/formField';
import {FormFieldControlState} from 'sentry/components/forms/formField/controlState';
import {t} from 'sentry/locale';

// XXX(epurkhiser): This is wrong, it should not be inheriting these props
import type {InputFieldProps} from './inputField';

interface BaseSelectFieldProps<TValue, TOption extends SelectValue<TValue>>
  extends
    Omit<InputFieldProps, 'value'>,
    Omit<
      ControlProps<TValue, TOption>,
      | 'ref'
      | 'aria-invalid'
      | 'onChange'
      | 'value'
      | 'options'
      | 'disabled'
      | 'creatable'
      | 'name'
      | 'onBlur'
      | 'onFocus'
      | 'onKeyDown'
      | 'openMenuOnFocus'
      | 'placeholder'
      | 'searchable'
      | 'tabIndex'
      | 'menuFooter'
      | 'menuPortalTarget'
    > {
  /**
   * Should the select be clearable?
   */
  allowClear?: boolean;
  /**
   * Should the select allow empty values?
   */
  allowEmpty?: boolean;
  /**
   * Allow specific options to be 'confirmed' with a confirmation message.
   *
   * The key is the value that should be confirmed, the value is the message
   * to display in the confirmation modal.
   *
   * XXX: This only works if the value object has a `value` attribute in the
   * option. The types do not correctly reflect this so be careful!
   */
  confirm?: Record<string, React.ReactNode>;
  creatable?: boolean;
  options?: ControlProps<TValue, TOption>['options'];
  value?: ControlProps<TValue, TOption>['value'];
}

export type SelectFieldProps<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
> = BaseSelectFieldProps<TValue, TOption> &
  DistributedPick<
    BaseSelectProps<TValue, TOption>,
    'menuFooter' | 'menuPortalTarget' | 'openMenuOnFocus' | 'searchable'
  >;

/**
 * Required to type guard for readonly T[] which is a readonly Array
 */
function isArray<TOption>(
  maybe: TOption | readonly TOption[]
): maybe is readonly TOption[] {
  return Array.isArray(maybe);
}

function defaultFormatMessageValue(value: any, props: any) {
  const options: ReadonlyArray<SelectValue<unknown>> | undefined = props.options;
  const option = options?.find(selectOption => selectOption.value === value);
  return option ? option.label : value;
}

export function SelectField<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
>({
  allowClear = false,
  placeholder: placeholderProp = '--',
  multiple = false,
  formatMessageValue = defaultFormatMessageValue,
  confirm,
  hideControlState,
  ...otherProps
}: SelectFieldProps<TValue, TOption>) {
  const handleChange = (
    onBlur: InputFieldProps['onBlur'],
    onChange: InputFieldProps['onChange'],
    optionObj: TOption | readonly TOption[] | null | undefined
  ) => {
    let value: any;

    // If optionObj is empty, then it probably means that the field was "cleared"
    if (!optionObj) {
      value = optionObj;
    } else if (multiple && isArray(optionObj)) {
      // List of optionObjs
      value = optionObj.map(({value: val}) => val);
    } else if (!isArray(optionObj)) {
      value = optionObj.value;
    }

    onChange?.(value, {});

    // Prevent onBlur from firing when toggling options in a multi-select.
    // Instead,onBlur is handled once at the component level.
    if (!multiple) {
      onBlur?.(value, {});
    }
  };

  return (
    <FormField
      {...otherProps}
      placeholder={placeholderProp}
      formatMessageValue={formatMessageValue}
      hideControlState
      flexibleControlStateSize
    >
      {(fieldProps: any) => {
        const {
          id,
          onChange,
          onBlur,
          required: _required,
          children: _children,
          disabled,
          disabledReason,
          model,
          name,
          placeholder,
          options,
          ...props
        } = fieldProps;
        const value = multiple
          ? Array.isArray(props.value)
            ? props.value
            : props.value === undefined || props.value === null || props.value === ''
              ? []
              : [props.value]
          : (props.value ?? null);
        return (
          <Tooltip
            aria-label={t('Field availability')}
            title={disabledReason}
            disabled={!disabled}
          >
            <Select
              {...props}
              options={options ?? []}
              value={value}
              placeholder={placeholder}
              disabled={disabled}
              id={id}
              clearable={allowClear}
              multiple={multiple}
              trailingItems={
                <Fragment>
                  {!hideControlState && (
                    <FormFieldControlState model={model} name={name} />
                  )}
                  {props.trailingItems}
                </Fragment>
              }
              styles={{
                control: (provided: any) => ({...provided, height: 'auto'}),
                ...props.styles,
              }}
              onChange={(val: any) => {
                try {
                  if (!confirm) {
                    handleChange(onBlur, onChange, val);
                    return;
                  }

                  // Support 'confirming' selections
                  const previousValue = props.value?.toString();
                  // `val` may be null if clearing the select for an optional field
                  const newValue = val?.value?.toString();

                  // Value not marked for confirmation, or hasn't changed
                  if (!confirm[newValue] || previousValue === newValue) {
                    handleChange(onBlur, onChange, val);
                    return;
                  }

                  openConfirmModal({
                    onConfirm: () => handleChange(onBlur, onChange, val),
                    message: confirm[val?.value] ?? t('Continue with these changes?'),
                  });
                } catch (e: any) {
                  // Swallow expected error to prevent bubbling up.
                  if (e.message === 'Invalid selection. Field cannot be empty.') {
                    return;
                  }
                  throw e;
                }
              }}
              onBlur={() => {
                // For multiple selects, trigger onBlur when the component actually loses focus
                // (as opposed to on every selection which would close the menu)
                if (multiple) {
                  onBlur?.(props.value, {});
                }
              }}
            />
          </Tooltip>
        );
      }}
    </FormField>
  );
}
