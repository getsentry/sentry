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
  const text = stringify?.(option) ?? option.textValue;
  const texts =
    text === undefined ? [option.label, option.value].filter(isPrimitiveText) : [text];
  const search = input.trim();
  return Math.max(0, ...texts.map(part => getSearchScore(String(part), search)));
}

export function createFilter<
  TValue = unknown,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
>(config?: {
  stringify: (option: TOption) => string;
}): (option: TOption, input: string) => boolean {
  return (option, input) => scoreOption(option, input, config?.stringify) > 0;
}
