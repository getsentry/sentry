import styled from '@emotion/styled';

import {
  Select,
  type CreatableSelectCallProps,
  type SelectValue,
  type StandardSelectCallProps,
} from '@sentry/scraps/select';

export function AutomationBuilderSelect<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
>(props: StandardSelectCallProps<TValue, TOption>): React.JSX.Element;
export function AutomationBuilderSelect<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
>(props: CreatableSelectCallProps<TValue, TOption>): React.JSX.Element;
export function AutomationBuilderSelect<TValue, TOption extends SelectValue<TValue>>(
  props:
    | StandardSelectCallProps<TValue, TOption>
    | CreatableSelectCallProps<TValue, TOption>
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
