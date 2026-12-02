import type * as React from 'react';

import {Stack} from '@sentry/scraps/layout';

import type {OptionDefinition, OptionValue} from './options';

type LayoutProps = {
  children: React.ReactNode;
  label: React.ReactNode;
  hintText?: React.ReactNode;
  required?: boolean;
};

/**
 * The parts of a Scraps form field (from `form.AppField` or `AutoSaveForm`)
 * that an option needs.
 */
type OptionFieldApi = {
  Input: (props: {
    onChange: (value: string) => void;
    value: string;
    disabled?: boolean | string;
    placeholder?: string;
    type?: 'text' | 'email' | 'url';
  }) => React.ReactNode;
  Layout: {
    Row: (props: LayoutProps) => React.ReactNode;
    Stack: (props: LayoutProps) => React.ReactNode;
  };
  RadioGroup: (props: {
    children: (components: {
      Item: (props: {children: React.ReactNode; value: string}) => React.JSX.Element;
    }) => React.ReactNode;
    onChange: (value: string) => void;
    value: string;
    disabled?: boolean | string;
  }) => React.ReactNode;
  Switch: (props: {
    checked: boolean;
    onChange: (value: boolean) => void;
    disabled?: boolean | string;
  }) => React.ReactNode;
  handleChange: (value: OptionValue) => void;
  state: {value: OptionValue | undefined};
};

type OptionFieldConfig = {
  definition: OptionDefinition;
  required: boolean;
  disabled?: boolean | string;
};

/**
 * Builds the render function for an option's `form.AppField` or `AutoSaveForm`,
 * so the install wizard and admin settings render options the same way.
 */
export function renderOptionField({definition, required, disabled}: OptionFieldConfig) {
  return function renderField(field: OptionFieldApi) {
    const value = field.state.value;
    const stringValue = typeof value === 'string' ? value : '';

    switch (definition.type) {
      case 'boolean':
        return (
          <field.Layout.Row
            label={definition.label}
            hintText={definition.help}
            required={required}
          >
            <field.Switch
              checked={value === true}
              onChange={field.handleChange}
              disabled={disabled}
            />
          </field.Layout.Row>
        );
      case 'radio':
        // Radio options have long labels, so they stack below the label instead
        // of sharing a row with it.
        return (
          <field.Layout.Stack
            label={definition.label}
            hintText={definition.help}
            required={required}
          >
            <field.RadioGroup
              value={stringValue}
              onChange={field.handleChange}
              disabled={disabled}
            >
              {({Item}) => (
                <Stack gap="sm">
                  {definition.choices.map(([choice, choiceLabel]) => (
                    <Item key={choice} value={choice}>
                      {choiceLabel}
                    </Item>
                  ))}
                </Stack>
              )}
            </field.RadioGroup>
          </field.Layout.Stack>
        );
      case 'text':
      case 'email':
      case 'url':
        return (
          <field.Layout.Row
            label={definition.label}
            hintText={definition.help}
            required={required}
          >
            <field.Input
              type={definition.type}
              placeholder={definition.placeholder}
              value={stringValue}
              onChange={field.handleChange}
              disabled={disabled}
            />
          </field.Layout.Row>
        );
    }
  };
}
