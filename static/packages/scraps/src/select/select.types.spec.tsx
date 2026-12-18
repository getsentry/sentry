import type * as React from 'react';
import {Fragment} from 'react';
import {expectTypeOf} from 'expect-type';
import type {DistributedPick} from 'type-fest';

import {
  FruitMultiValueLabel,
  FruitOptionLabel,
  FruitValue,
  options,
} from '../../test/selectFixtures';
import type {SelectAsyncField} from '../form/field/selectAsyncField';
import type {SelectFieldProps} from '../form/field/selectField';

import {createFilter} from './filter';
import {Select} from './select';
import type {ControlProps} from './select';
import type {SelectComponents, SelectValue, StylesConfig} from './types';

it('allows controlling the menu only without a mode', () => {
  type MenuMode = DistributedPick<ControlProps<string>, 'mode' | 'isOpen'>;
  type MenuModeFromParameters = DistributedPick<
    Parameters<typeof Select<string>>[0],
    'mode' | 'isOpen'
  >;

  expectTypeOf<{mode: 'inline'}>().toExtend<MenuMode>();
  expectTypeOf<{mode: 'closed'}>().toExtend<MenuMode>();
  expectTypeOf<{isOpen: boolean}>().toExtend<MenuMode>();
  expectTypeOf<{mode: 'auto'}>().not.toExtend<MenuMode>();
  expectTypeOf<{isOpen: boolean; mode: 'inline'}>().not.toExtend<MenuMode>();
  expectTypeOf<{isOpen: boolean; mode: 'closed'}>().not.toExtend<MenuMode>();
  expectTypeOf<MenuModeFromParameters>().toEqualTypeOf<MenuMode>();
});

it('allows a menu footer only when the menu renders inline', () => {
  type MenuProps = DistributedPick<
    | ControlProps<string>
    | SelectFieldProps<string>
    | Parameters<typeof SelectAsyncField<unknown, string>>[0],
    'menuFooter' | 'menuPortalTarget'
  >;

  expectTypeOf<{menuFooter: string; menuPortalTarget: null}>().toExtend<MenuProps>();
  expectTypeOf<{menuPortalTarget: HTMLElement | null}>().toExtend<MenuProps>();
  expectTypeOf<{
    menuFooter: string;
    menuPortalTarget: HTMLElement | null;
  }>().not.toExtend<MenuProps>();
});

describe('selection types', () => {
  it.each([true, false])(
    'preserves custom fields on menu options when creatable is a runtime boolean (%s)',
    creatable => {
      const choices = [{value: 1, label: 'One', details: 'Number'}];
      type MenuOption = (typeof choices)[number];
      type SelectedOption = MenuOption | SelectValue<number | string>;
      const select = (
        <Select
          creatable={creatable}
          options={choices}
          value={null}
          components={{
            OptionLabel: ({option}) => {
              expectTypeOf(option).toEqualTypeOf<MenuOption>();
              return option.details;
            },
            Value: ({option}) => {
              expectTypeOf(option).toEqualTypeOf<SelectedOption>();
              return option.label;
            },
          }}
          onChange={option => {
            expectTypeOf(option).toEqualTypeOf<SelectedOption>();
          }}
        />
      );

      expect(select).toBeDefined();
    }
  );

  it('rejects mismatched values and callbacks across all overloads', () => {
    const isValueEqual = (a: string, b: number) => a === String(b);
    const invalid = (
      <Fragment>
        {/* @ts-expect-error The options have string values. */}
        <Select options={options} value={1} disabled />
        {/* @ts-expect-error Both arguments must have the same value type. */}
        <Select options={[]} value={null} isValueEqual={isValueEqual} disabled />
      </Fragment>
    );

    expect(invalid).toBeDefined();
  });

  it('checks option types and required props for content components', () => {
    type Option = (typeof options)[number];
    type ValueComponent = NonNullable<SelectComponents<Option>['Value']>;
    type OptionLabel = NonNullable<SelectComponents<Option>['OptionLabel']>;
    type MultiValueLabel = NonNullable<SelectComponents<Option>['MultiValueLabel']>;

    expectTypeOf<typeof FruitValue>().toMatchTypeOf<ValueComponent>();
    expectTypeOf<typeof FruitOptionLabel>().toMatchTypeOf<OptionLabel>();
    expectTypeOf<typeof FruitMultiValueLabel>().toMatchTypeOf<MultiValueLabel>();
    expectTypeOf<
      (props: {option: SelectValue<number>}) => React.ReactNode
    >().not.toMatchTypeOf<ValueComponent>();
    expectTypeOf<
      (props: {option: SelectValue<number>}) => React.ReactNode
    >().not.toMatchTypeOf<OptionLabel>();
    expectTypeOf<
      (props: {children: React.ReactNode; option: SelectValue<number>}) => React.ReactNode
    >().not.toMatchTypeOf<MultiValueLabel>();
    expectTypeOf<'Input' | 'Control' | 'Option'>().not.toMatchTypeOf<
      keyof SelectComponents<Option>
    >();
    expectTypeOf<
      (props: {option: Option; required: string}) => React.ReactNode
    >().not.toMatchTypeOf<ValueComponent>();
  });

  it('infers option objects for single, clearable, and multiple selections', () => {
    const single = (
      <Select
        creatable={false}
        options={options}
        value="apple"
        onChange={option => {
          expectTypeOf(option).toEqualTypeOf<(typeof options)[number]>();
        }}
      />
    );
    const clearable = (
      <Select
        clearable
        options={options}
        value={null}
        onChange={option => {
          expectTypeOf(option).toEqualTypeOf<(typeof options)[number] | null>();
        }}
      />
    );
    const multiple = (
      <Select
        multiple
        clearable
        options={options}
        value={['apple']}
        onChange={selected => {
          expectTypeOf(selected).toEqualTypeOf<typeof options>();
        }}
      />
    );

    expect([single, clearable, multiple]).toBeDefined();
  });

  it('infers number and object values without changing the callback payload', () => {
    const number = (
      <Select
        options={[{value: 1, label: 'One'}]}
        value={1}
        onChange={option => {
          expectTypeOf(option.value).toEqualTypeOf<number>();
        }}
      />
    );
    const object = (
      <Select
        options={[{value: {id: 1}, label: 'One'}]}
        value={{id: 1}}
        isValueEqual={(a, b) => a.id === b.id}
        onChange={option => {
          expectTypeOf(option.value).toEqualTypeOf<{id: number}>();
        }}
      />
    );

    expect([number, object]).toBeDefined();
  });

  it('allows disabled selects to omit onChange while retaining typed callbacks', () => {
    const single = <Select disabled options={options} value="apple" />;
    const clearable = <Select disabled clearable options={options} value={null} />;
    const multiple = <Select disabled multiple options={options} value={['apple']} />;

    const withCallbacks = (
      <Fragment>
        <Select
          disabled
          options={options}
          value="apple"
          onChange={option => {
            expectTypeOf(option).toEqualTypeOf<(typeof options)[number]>();
          }}
        />
        <Select
          disabled
          clearable
          options={options}
          value={null}
          onChange={option => {
            expectTypeOf(option).toEqualTypeOf<(typeof options)[number] | null>();
          }}
        />
        <Select
          disabled
          multiple
          options={options}
          value={[]}
          onChange={selected => {
            expectTypeOf(selected).toEqualTypeOf<typeof options>();
          }}
        />
      </Fragment>
    );

    expect([single, clearable, multiple, withCallbacks]).toBeDefined();
  });

  it('requires searchable to be explicitly true when openMenuOnFocus is passed', () => {
    type Option = (typeof options)[number];
    type Props = {
      onChange: (option: Option) => void;
      openMenuOnFocus: boolean;
      options: typeof options;
      value: string;
    };

    expectTypeOf<Props & {searchable: true}>().toMatchTypeOf<
      ControlProps<string, Option>
    >();
    expectTypeOf<Props>().not.toMatchTypeOf<ControlProps<string, Option>>();
    expectTypeOf<Props & {searchable: false}>().not.toMatchTypeOf<
      ControlProps<string, Option>
    >();
  });

  it('requires onChange unless disabled is always true', () => {
    type Option = (typeof options)[number];
    expectTypeOf<{options: typeof options; value: string}>().not.toMatchTypeOf<
      ControlProps<string, Option>
    >();
    expectTypeOf<{
      disabled: false;
      options: typeof options;
      value: string;
    }>().not.toMatchTypeOf<ControlProps<string, Option>>();
    expectTypeOf<{
      disabled: boolean;
      options: typeof options;
      value: string;
    }>().not.toMatchTypeOf<ControlProps<string, Option>>();
    expectTypeOf<{disabled: true; options: typeof options}>().not.toMatchTypeOf<
      ControlProps<string, Option>
    >();
    expectTypeOf<{
      disabled: true;
      multiple: true;
      options: typeof options;
      value: string;
    }>().not.toMatchTypeOf<ControlProps<string, Option>>();
  });

  it('infers values and custom option data from options without a selected value', () => {
    const objectOptions = [{value: {id: 1}, label: 'One', searchKey: 'first'}];
    type TOption = (typeof objectOptions)[number];
    const styles: StylesConfig = {option: base => base};
    const select = (
      <Select
        value={null}
        options={objectOptions}
        styles={styles}
        isValueEqual={(a, b) => {
          expectTypeOf(a).toEqualTypeOf<{id: number}>();
          expectTypeOf(b).toEqualTypeOf<{id: number}>();
          return a.id === b.id;
        }}
        filterOption={option => {
          expectTypeOf(option).toEqualTypeOf<TOption>();
          return option.searchKey === 'first';
        }}
        components={{
          Value: ({option}) => {
            expectTypeOf(option).toEqualTypeOf<TOption>();
            return option.searchKey;
          },
          OptionLabel: ({option}) => {
            expectTypeOf(option).toEqualTypeOf<TOption>();
            return option.searchKey;
          },
        }}
        onChange={option => {
          expectTypeOf(option).toEqualTypeOf<TOption>();
        }}
      />
    );
    const clearable = (
      <Select
        clearable
        options={objectOptions}
        value={null}
        isValueEqual={(a, b) => {
          expectTypeOf(a).toEqualTypeOf<{id: number}>();
          expectTypeOf(b).toEqualTypeOf<{id: number}>();
          return a.id === b.id;
        }}
        onChange={option => {
          expectTypeOf(option).toEqualTypeOf<TOption | null>();
        }}
      />
    );

    expect([select, clearable]).toBeDefined();
  });

  it('infers custom option data from readonly groups with an empty selection', () => {
    const groupedOptions = [{label: 'Fruit', options}] as const;
    const select = (
      <Select
        multiple
        options={groupedOptions}
        value={[]}
        components={{
          MultiValueLabel: ({option}) => {
            expectTypeOf(option).toEqualTypeOf<(typeof options)[number]>();
            return option.details;
          },
        }}
        styles={{
          option: (base, {data}) => {
            expectTypeOf(data).toEqualTypeOf<(typeof options)[number]>();
            return base;
          },
        }}
        onChange={selected => {
          expectTypeOf(selected).toEqualTypeOf<typeof options>();
        }}
      />
    );

    expect(select).toBeDefined();
  });

  it('preserves custom option data in filters and style overrides', () => {
    type TOption = SelectValue<number> & {searchKey: string};
    const filter = createFilter({stringify: (option: TOption) => option.searchKey});
    expectTypeOf(filter).toEqualTypeOf<(option: TOption, input: string) => boolean>();
    const styles: StylesConfig<number, TOption> = {
      option: (base, {data}) => {
        expectTypeOf(data).toEqualTypeOf<TOption>();
        return base;
      },
    };

    expect(styles).toBeDefined();
  });

  it('rejects scalar multiple values and array single values', () => {
    type Option = (typeof options)[number];
    expectTypeOf<{
      multiple: true;
      onChange: (options: Option[]) => void;
      options: typeof options;
      value: string;
    }>().not.toMatchTypeOf<ControlProps<string, Option>>();
    expectTypeOf<{
      multiple: false;
      onChange: (option: Option) => void;
      options: typeof options;
      value: string[];
    }>().not.toMatchTypeOf<ControlProps<string, Option>>();
    expectTypeOf<{
      multiple: false;
      onChange: (option: SelectValue<readonly string[]>) => void;
      options: Array<{value: readonly string[]}>;
      value: readonly string[];
    }>().not.toMatchTypeOf<ControlProps<readonly string[]>>();
  });

  it('requires controlled selection and options without exposing defaults or choices', () => {
    type Option = (typeof options)[number];
    expectTypeOf<Omit<ControlProps<string, Option>, 'options'>>().not.toMatchTypeOf<
      ControlProps<string, Option>
    >();
    expectTypeOf<Omit<ControlProps<string, Option>, 'value'>>().not.toMatchTypeOf<
      ControlProps<string, Option>
    >();
    expectTypeOf<Omit<ControlProps<string, Option>, 'onChange'>>().not.toMatchTypeOf<
      ControlProps<string, Option>
    >();
    expectTypeOf<'defaultValue'>().not.toMatchTypeOf<
      keyof ControlProps<string, Option>
    >();
    expectTypeOf<'choices'>().not.toMatchTypeOf<keyof ControlProps<string, Option>>();
    expectTypeOf<
      Extract<
        keyof ControlProps<string, Option>,
        'emptyOptionLabel' | 'inFieldLabel' | 'optionHeight'
      >
    >().toBeNever();
    expectTypeOf<'indicator'>().not.toMatchTypeOf<keyof ControlProps<string, Option>>();
  });
});
