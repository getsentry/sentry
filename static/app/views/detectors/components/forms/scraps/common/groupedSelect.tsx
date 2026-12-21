import {Fragment, type Ref} from 'react';

import {Container} from '@sentry/scraps/layout';
import {Select, type SelectValue} from '@sentry/scraps/select';

interface GroupedSelectProps {
  'aria-describedby': string;
  'aria-invalid': boolean;
  disabled: boolean;
  id: string;
  indicator: React.ReactNode;
  name: string;
  onBlur: () => void;
  onChange: (value: string | null) => void;
  options: ReadonlyArray<{label: string; options: Array<SelectValue<string>>}>;
  placeholder: string;
  ref: Ref<HTMLInputElement>;
  value: string | null;
  'aria-label'?: string;
  clearable?: boolean;
  isLoading?: boolean;
  onInputChange?: (value: string) => void;
  size?: 'sm' | 'md';
}

/**
 * A `Select` with grouped options, for use inside `field.Base`. The form
 * system's `field.Select` only takes a flat list of options.
 */
export function GroupedSelect({
  ref,
  indicator,
  onChange,
  onBlur,
  clearable,
  value,
  ...props
}: GroupedSelectProps) {
  const selectionProps = clearable ? {clearable: true as const, value} : {value};

  return (
    <Container flex={1} minWidth={0}>
      <Select<string>
        {...props}
        {...selectionProps}
        inputRef={ref}
        blurInputOnSelect={false}
        trailingItems={<Fragment>{indicator}</Fragment>}
        onBlur={onBlur}
        onChange={(option: SelectValue<string> | null) => {
          onChange(option?.value ?? null);
          onBlur();
        }}
      />
    </Container>
  );
}
