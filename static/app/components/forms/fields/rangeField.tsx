import {FormField} from 'sentry/components/forms/formField';
import type {SliderProps} from 'sentry/components/slider';
import {Slider} from 'sentry/components/slider';

// XXX(epurkhiser): This is wrong, it should not be inheriting these props
import type {InputFieldProps} from './inputField';

export interface RangeFieldProps
  extends
    Omit<SliderProps, 'value' | 'defaultValue' | 'disabled' | 'error'>,
    Omit<
      InputFieldProps,
      | 'disabled'
      | 'field'
      | 'step'
      | 'onChange'
      | 'max'
      | 'min'
      | 'onFocus'
      | 'onBlur'
      | 'css'
      | 'formatMessageValue'
    > {
  disabledReason?: string;
}

function defaultFormatMessageValue(value: number | '', {formatLabel}: RangeFieldProps) {
  return formatLabel?.(value) ?? value;
}

export function RangeField(otherProps: RangeFieldProps) {
  const props: InputFieldProps = {
    ...otherProps,
    formatMessageValue: defaultFormatMessageValue,
  };

  return (
    <FormField {...props}>
      {({
        children: _children,
        onChange: fieldOnChange,
        label,
        onBlur,
        value,
        ...fieldProps
      }: any) => (
        <Slider
          {...fieldProps}
          aria-label={label}
          showThumbLabels
          value={value}
          onChangeEnd={val => onBlur(val, new MouseEvent(''))}
          onChange={val => fieldOnChange(val, new MouseEvent(''))}
        />
      )}
    </FormField>
  );
}
