import styled from '@emotion/styled';

import {
  Select,
  type ControlProps,
  type CreatableControlProps,
  type SelectValue,
} from '@sentry/scraps/select';

export function AutomationBuilderSelect<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
>(props: ControlProps<TValue, TOption>): React.JSX.Element;
export function AutomationBuilderSelect<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
>(props: CreatableControlProps<TValue, TOption>): React.JSX.Element;
export function AutomationBuilderSelect<TValue, TOption extends SelectValue<TValue>>(
  props: ControlProps<TValue, TOption> | CreatableControlProps<TValue, TOption>
) {
  return <StyledSelect size="sm" {...props} />;
}

const StyledSelect = styled(Select)`
  min-width: 180px;
  padding: 0;
  > div {
    padding-left: 0;
  }
  border: none;
` as typeof Select;
