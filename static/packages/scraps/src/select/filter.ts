import {getSearchScore} from '../fzf';

import type {SelectValue} from './types';

function isPrimitiveText(value: unknown): value is string | number {
  return typeof value === 'string' || typeof value === 'number';
}

export function scoreOption<TOption extends SelectValue<unknown>>(
  option: TOption,
  input: string,
  stringify?: (option: TOption) => string
) {
  const text =
    stringify?.(option) ??
    option.textValue ??
    [option.label, option.value].filter(isPrimitiveText).join(' ');
  return getSearchScore(text, input.trim());
}

export function createFilter<
  TValue = unknown,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
>(config?: {
  stringify: (option: TOption) => string;
}): (option: TOption, input: string) => boolean {
  return (option, input) => scoreOption(option, input, config?.stringify) > 0;
}
