import type {FormEvent, ReactNode} from 'react';

import {Switch, type SwitchProps} from '@sentry/scraps/switch';
import {Tooltip} from '@sentry/scraps/tooltip';

import {FormField} from 'sentry/components/forms/formField';

// XXX(epurkhiser): This is wrong, it should not be inheriting these props
import type {InputFieldProps, OnEvent} from './inputField';

export function BooleanField(fieldProps: InputFieldProps) {
  return (
    <FormField {...fieldProps} resetOnError>
      {({
        children: _children,
        onChange,
        onBlur,
        value,
        disabled,
        disabledReason,
        ...props
      }: {
        disabled: boolean;
        onBlur: OnEvent;
        onChange: OnEvent;
        type: string;
        value: any;
        children?: ReactNode;
        disabledReason?: string;
      }) => {
        const handleChange = (event: FormEvent<HTMLInputElement>) => {
          const newValue = !value;
          onChange(newValue, event);
          onBlur(newValue, event);
        };

        const {type: _, ...propsWithoutType} = props;
        const switchProps: SwitchProps = {
          ...propsWithoutType,
          size: 'lg',
          checked: Boolean(value),
          disabled,
        };

        return (
          <Tooltip title={disabledReason} skipWrapper disabled={!disabled}>
            <Switch {...switchProps} onChange={handleChange} />
          </Tooltip>
        );
      }}
    </FormField>
  );
}
