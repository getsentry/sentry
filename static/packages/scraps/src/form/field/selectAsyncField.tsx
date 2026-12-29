import {useState} from 'react';
import {useDebouncedValue} from '@tanstack/react-pacer';
import {useQuery, type UseQueryOptions} from '@tanstack/react-query';
import type {DistributedOmit} from 'type-fest';

import type {SelectValue} from '@sentry/scraps/select';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import {type BaseFieldProps} from './baseField';
import {SelectField, type SelectFieldProps} from './selectField';

type SelectAsyncFieldProps<
  TData,
  TValue,
  TOption extends SelectValue<TValue>,
> = BaseFieldProps<HTMLInputElement> &
  DistributedOmit<
    SelectFieldProps<TValue, TOption>,
    'options' | 'loading' | 'onInputChange' | 'error'
  > & {
    /**
     * Query configuration - function receives debounced input, returns query options.
     * Use `select` to transform API data to options with full object as value.
     *
     * @example
     * queryOptions={(debouncedInput) => {
     *   const baseOptions = apiOptions.as<MyType[]>()(path, {
     *     path: {...},
     *     query: {query: debouncedInput},
     *     staleTime: 30_000,
     *   });
     *   return {
     *     ...baseOptions,
     *     select: raw => baseOptions.select(raw).map(item => ({
     *       value: item,
     *       label: item.name,
     *       details: item.description,
     *     })),
     *   };
     * }}
     */
    queryOptions: (
      debouncedInput: string
    ) => UseQueryOptions<TData, Error, ReadonlyArray<TOption & SelectValue<TValue>>, any>;
    /** Returns the message to show when options fail to load. */
    getErrorMessage?: (error: Error) => string;
    /**
     * Options available before loading, such as the option of a saved value. They are
     * listed only while selected, when the loaded options lack them.
     */
    knownOptions?: ReadonlyArray<TOption & SelectValue<TValue>>;
  };

const DEBOUNCE_MS = 250;

export function SelectAsyncField<
  TData,
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
>({
  queryOptions,
  knownOptions = [],
  getErrorMessage,
  ...props
}: SelectAsyncFieldProps<TData, TValue, TOption>) {
  const {t} = useTranslation();
  // Internal state for search input
  const [inputValue, setInputValue] = useState('');
  const [debouncedInput] = useDebouncedValue(inputValue, {wait: DEBOUNCE_MS});
  // Search results go away when the search ends, so keep the options picked from them.
  const [pickedOptions, setPickedOptions] = useState<typeof knownOptions>([]);

  // Fetch options using the provided queryOptions
  const {data = [], error, isPending} = useQuery(queryOptions(debouncedInput));

  const isValueEqual = props.isValueEqual ?? Object.is;
  const includesOption = (
    values: ReadonlyArray<TValue | null>,
    option: SelectValue<TValue>
  ) => values.some(value => value !== null && isValueEqual(option.value, value));

  // Select shows a value only if it has an option for it. Without one, the field looks
  // empty but still submits the value.
  const selectedValues = props.multiple ? props.value : [props.value];
  const options = [...data];
  for (const option of [...knownOptions, ...pickedOptions]) {
    if (
      includesOption(selectedValues, option) &&
      !includesOption(
        options.map(({value}) => value),
        option
      )
    ) {
      options.unshift(option);
    }
  }

  const onChange = props.onChange as (value: TValue | TValue[] | null) => void;
  const errorMessage = error
    ? (getErrorMessage?.(error) ?? t('Unable to load options'))
    : undefined;

  return (
    <SelectField
      {...props}
      onChange={(value: TValue | TValue[] | null) => {
        const values = props.multiple ? (value as TValue[]) : [value as TValue | null];
        setPickedOptions(options.filter(option => includesOption(values, option)));
        onChange(value);
      }}
      options={options}
      loading={isPending || inputValue !== debouncedInput}
      error={errorMessage}
      noOptionsMessage={errorMessage ? () => errorMessage : props.noOptionsMessage}
      onInputChange={setInputValue}
    />
  );
}
