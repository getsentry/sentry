import type * as React from 'react';
import {useId} from 'react';

import {useAutoSaveContext} from '@sentry/scraps/form/autoSaveContext';
import {getLabelId} from '@sentry/scraps/form/field/fieldIds';
import {
  GroupProvider,
  useGroupItemContext,
  type GroupContextValue,
} from '@sentry/scraps/form/field/groupContext';
import {FieldMeta} from '@sentry/scraps/form/field/meta';
import {fieldComponent, type FieldWithValue} from '@sentry/scraps/form/formHelpers';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Radio} from '@sentry/scraps/radio';
import {Text} from '@sentry/scraps/text';
import {ToggleCard, type ToggleCardProps} from '@sentry/scraps/toggleCard';

import {useAutoSaveIndicator} from './baseField';

/** @public Required by generated form declarations. */
export interface RadioGroupProps<T extends string> {
  children: (components: {
    Card: (props: RadioCardProps<NoInfer<T>>) => React.JSX.Element;
    Item: (props: RadioItemProps<NoInfer<T>>) => React.JSX.Element;
  }) => React.ReactNode;
  onChange: (value: NoInfer<T>) => void;
  value: T;
  disabled?: boolean | string;
}

function RadioGroup({
  children,
  value,
  onChange,
  disabled,
  field,
}: RadioGroupProps<string> & {field: FieldWithValue<unknown>}) {
  const labelId = getLabelId(field);
  const autoSaveContext = useAutoSaveContext();
  const indicator = useAutoSaveIndicator(field);

  const isDisabled = !!disabled || autoSaveContext?.status === 'pending';

  const contextValue: GroupContextValue = {
    name: field.name,
    isChecked: itemValue => itemValue === value,
    onChange: (newValue: string) => {
      onChange(newValue);
      if (autoSaveContext) {
        // Radios should reset to previous value on error
        // oxlint-disable-next-line react/immutability
        autoSaveContext.resetOnErrorRef.current = true;
        field.handleBlur();
      }
    },
    onBlur: field.handleBlur,
    disabled: isDisabled,
    'aria-invalid': !field.meta.isValid,
  };

  return (
    <GroupProvider value={contextValue}>
      <Flex role="radiogroup" aria-labelledby={labelId} gap="sm" align="center">
        {children(radioGroupComponents)}
        {indicator ?? (autoSaveContext ? <Flex width="14px" flexShrink={0} /> : null)}
        <FieldMeta.Status disabled={disabled} />
      </Flex>
    </GroupProvider>
  );
}

/** @public Required by generated form declarations. */
export interface RadioItemProps<T extends string> {
  children: React.ReactNode;
  value: T;
  description?: React.ReactNode;
}

function RadioItem({children, value, description}: RadioItemProps<string>) {
  const {checked, onChange, ...fieldProps} = useGroupItemContext(value);
  const descriptionId = useId();

  return (
    <Flex as="label" gap="sm" align="start" margin="0">
      <Radio
        {...fieldProps}
        aria-describedby={description ? descriptionId : undefined}
        value={value}
        checked={checked}
        onChange={() => onChange(value, true)}
      />
      <Stack gap="xs" paddingTop="xs">
        <Text bold={false}>{children}</Text>
        {description && (
          <Text bold={false} size="sm" variant="muted" id={descriptionId}>
            {description}
          </Text>
        )}
      </Stack>
    </Flex>
  );
}

interface RadioCardProps<T extends string> {
  children: React.ReactNode;
  value: T;
  padding?: ToggleCardProps['padding'];
}

function RadioCard({children, value, padding}: RadioCardProps<string>) {
  const {checked, onChange, ...fieldProps} = useGroupItemContext(value);

  return (
    <ToggleCard
      {...fieldProps}
      variant="radio"
      padding={padding}
      value={value}
      checked={checked}
      onChange={() => onChange(value, true)}
    >
      {children}
    </ToggleCard>
  );
}

const radioGroupComponents = {Card: RadioCard, Item: RadioItem};

// The callback ties the item values to the selected value's type. The runtime
// components stay shared so that rendering the callback does not remount items.
export const RadioGroupField = fieldComponent.loose(RadioGroup, 'field') as <
  T extends string,
>(
  props: RadioGroupProps<T>
) => React.JSX.Element;
