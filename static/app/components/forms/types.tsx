import type {DistributedOmit} from 'type-fest';

import type {AlertProps} from '@sentry/scraps/alert';
import type {SelectOption, SingleSelectProps} from '@sentry/scraps/compactSelect';
import type {ControlProps, SelectValue, createFilter} from '@sentry/scraps/select';

import type {SliderProps} from 'sentry/components/slider';
import type {Choices} from 'sentry/types/core';

import type {InputFieldProps} from './fields/inputField';
import type {FormModel} from './model';

type FieldType =
  | 'array'
  | 'blank'
  | 'bool'
  | 'boolean'
  | 'choice_mapper'
  | 'datetime'
  | 'email'
  | 'file'
  | 'hidden'
  | 'multichoice'
  | 'number'
  | 'radio'
  | 'secret'
  | 'separator'
  | 'string'
  | 'text'
  | 'url'
  | 'table';

export type FieldValue = any;

// TODO(ts): A lot of these attributes are missing correct types. We'll likely
// need to introduce some generics in here to get rid of some of these anys.

interface BaseField {
  name: string;
  'aria-label'?: string;
  autosize?: boolean;
  choices?:
    | ((props: Record<string, any>) => void)
    | ReadonlyArray<Readonly<[number | string, React.ReactNode]>>;
  confirm?: Record<string, React.ReactNode | boolean>;
  defaultValue?: FieldValue;
  disabled?: boolean | ((props: any) => boolean);
  disabledReason?: React.ReactNode | ((props: any) => React.ReactNode);
  extraHelp?: string;
  flexibleControlStateSize?: boolean;
  formatLabel?: (value: number | '') => React.ReactNode;
  /**
   * Function to format the value displayed in the undo toast. May also be
   * specified as false to disable showing the changed fields in the toast.
   */
  formatMessageValue?: boolean | ((props: any) => React.ReactNode);
  getData?: (data: Record<PropertyKey, unknown>) => Record<PropertyKey, unknown>;
  getValue?: (value: FieldValue) => any;
  help?: React.ReactNode | ((props: any) => React.ReactNode);
  hideLabel?: boolean;
  // TODO(ts): FormField prop?
  inline?: boolean;
  label?: React.ReactNode | (() => React.ReactNode);
  /**
   * May be used to give the field an aria-label when the field's label is a
   * react node.
   */
  labelText?: string;
  maxRows?: number;
  // TODO(ts): used in sentryAppPublishRequestModal
  meta?: string;

  monospace?: boolean;
  multiline?: boolean;
  onChange?: (value: FieldValue) => void;
  placeholder?: string | ((props: any) => React.ReactNode);
  required?: boolean;
  /** Does editing this field need to clear all other fields? */
  resetsForm?: boolean;
  rows?: number;
  saveMessage?: React.ReactNode | ((params: {value: FieldValue}) => string);
  saveMessageAlertVariant?: AlertProps['variant'];
  /**
   * If false, disable saveOnBlur for field, instead show a save/cancel button
   */
  saveOnBlur?: boolean;

  setValue?: (value: FieldValue, props?: any) => any;

  showHelpInTooltip?: boolean;

  stacked?: boolean;

  transformInput?: (value: FieldValue) => FieldValue;

  /** Does editing this field require the Form to load new configs? */
  updatesForm?: boolean;
  validate?: (data: {form: Record<string, any>; id: string}) => string[][];
  visible?: boolean | ((props: any) => boolean);
}

// TODO(ts): These are field specific props. May not be needed as we convert
// the fields as we can grab the props from them

interface CustomType {
  Component: (arg: BaseField) => React.ReactElement;
  type: 'custom';
}

type InputType = {type: 'string' | 'secret'} & {
  autoComplete?: string;
  maxLength?: number;
  minLength?: number;
};

type SelectControlType = {type: 'choice' | 'select'} & {
  allowClear?: boolean;
  // for new select
  defaultOptions?: Array<{label: string; value: any}> | boolean;
  filterOption?: ReturnType<typeof createFilter>;
  multiple?: boolean;
  noOptionsMessage?: () => string;
  options?: Array<SelectValue<any>>;
};

type TextareaType = {type: 'textarea'} & {autosize?: boolean; rows?: number};

type NumberType = {type: 'number'} & {max?: number; min?: number; step?: number};

type RangeType = {type: 'range'} & SliderProps;

type FileType = {type: 'file'} & {accept?: string[]};

type DateTimeType = {type: 'datetime'};

interface TableType {
  /**
   * A list of column keys for the table, in the order that you want
   * the columns to appear - order doesn't matter in columnLabels
   */
  columnKeys: string[];
  /**
   * An object with of column labels (headers) for the table.
   */
  columnLabels: Record<PropertyKey, React.ReactNode>;
  type: 'table';
  /**
   * The confirmation message before a row is deleted
   */
  confirmDeleteMessage?: string;
  // TODO(TS): Should we have addButtonText and allowEmpty here as well?
}

interface ChoiceMapperDefaultProps {
  /**
   * Text used for the 'add row' button.
   */
  addButtonText?: NonNullable<React.ReactNode>;
  /**
   * Automatically save even if fields are empty
   */
  allowEmpty?: boolean;
  /**
   * If using mappedSelectors to specifically map different choice selectors
   * per item specify this as true.
   */
  perItemMapping?: boolean;
}

type MappedSelector = DistributedOmit<
  ControlProps<string | number>,
  'options' | 'value' | 'onChange'
> & {choices?: Choices; options?: ControlProps<string | number>['options']};
type MappedSelectors = Record<string, MappedSelector>;

interface ChoiceMapperProps extends ChoiceMapperDefaultProps {
  /**
   * Props forwarded to the add mapping dropdown.
   */
  addDropdown: DistributedOmit<SingleSelectProps<string>, 'options' | 'clearable'> & {
    items: Array<SelectOption<string>>;
    noResultsMessage?: string;
    /**
     * Optional URL for async search. When provided, the dropdown will fetch
     * results from this endpoint instead of using the prepopulated items.
     */
    searchField?: string;
    url?: string;
  };
  /**
   * A list of column labels (headers) for the multichoice table. This should
   * have the same mapping keys as the mappedSelectors prop.
   */
  columnLabels: Record<string, React.ReactNode>;
  /**
   * Since we're saving an object, there isn't a great way to render the
   * change within the toast. Just turn off displaying the from/to portion of
   * the message.
   */
  formatMessageValue: boolean;
  /**
   * mappedSelectors controls how the Select control should render for each
   * column. This can be generalised so that each column renders the same set
   * of choices for each mapped item by providing an object with column
   * label keys mapping to the select descriptor, OR you may specify the set
   * of select descriptors *specific* to a mapped item, where the item value
   * maps to the object of column label keys to select descriptor.
   *
   * Example - All selects are the same per column:
   *
   * {
   *   'column_key1: {...select1},
   *   'column_key2: {...select2},
   * }
   *
   * Example - Selects differ for each of the items available:
   *
   * {
   *   'my_object_value':  {'column_key1': {...select1}, 'column_key2': {...select2}},
   *   'other_object_val': {'column_key1': {...select3}, 'column_key2': {...select4}},
   * }
   */
  mappedSelectors: MappedSelectors;
  onChange: InputFieldProps['onChange'];
  // TODO(ts) tighten this up.
  value: Record<string, any>;

  /**
   * Field controls get a boolean.
   */
  disabled?: boolean;

  /**
   * The label to show above the row name selected from the dropdown.
   */
  mappedColumnLabel?: React.ReactNode;

  // TODO(ts) This isn't aligned with InputField but that's what the runtime code had.
  onBlur?: () => void;
}

type ChoiceMapperType = {type: 'choice_mapper'} & ChoiceMapperProps;

export type Field = (
  | CustomType
  | SelectControlType
  | InputType
  | TextareaType
  | NumberType
  | RangeType
  | TableType
  | ChoiceMapperType
  | {type: FieldType}
  | FileType
  | DateTimeType
) &
  BaseField;

export type Data = Record<string, any>;

export type OnSubmitCallback = (
  data: Data,
  onSubmitSuccess: (data: Data) => void,
  onSubmitError: (error: any) => void,
  event: React.FormEvent,
  model: FormModel
) => void;
