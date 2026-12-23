import styled from '@emotion/styled';

import {Select, type SelectOverloadProps, type SelectValue} from '@sentry/scraps/select';

export function AutomationBuilderSelect<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
>(props: SelectOverloadProps<TValue, TOption, false>): React.JSX.Element;
export function AutomationBuilderSelect<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
>(props: SelectOverloadProps<TValue, TOption, true>): React.JSX.Element;
export function AutomationBuilderSelect<TValue, TOption extends SelectValue<TValue>>(
  props: SelectOverloadProps<TValue, TOption>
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
