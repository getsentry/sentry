import {useMemo, useRef} from 'react';
import styled from '@emotion/styled';
import {parseTime} from '@internationalized/date';
import {useDateSegment, useTimeField} from '@react-aria/datepicker';
import {useLocale} from '@react-aria/i18n';
import {
  type DateFieldState,
  type DateSegment,
  type TimeValue,
  useTimeFieldState,
} from '@react-stately/datepicker';

import {shouldUse24Hours} from 'sentry/utils/dates';

import type {TimeFieldProps} from './types';

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function TimeField({
  value,
  onChange,
  onBlur,
  disabled,
  withSeconds,
  size = 'md',
  'aria-invalid': isInvalid,
  'aria-label': ariaLabel,
}: TimeFieldProps) {
  const ref = useRef<HTMLDivElement>(null);
  const {locale} = useLocale();
  // The field state resets, and drops what is being typed, for every new `Time` object
  const timeValue = useMemo(() => parseTime(value), [value]);

  const props = {
    'aria-label': ariaLabel,
    value: timeValue,
    granularity: withSeconds ? ('second' as const) : ('minute' as const),
    // Without the 24-hour preference, follow the locale like native time inputs do
    hourCycle: shouldUse24Hours() ? (24 as const) : undefined,
    shouldForceLeadingZeros: true,
    isDisabled: disabled,
    isInvalid,
    onChange: (time: TimeValue | null) => {
      const newValue = time?.toString().slice(0, withSeconds ? 8 : 5);
      if (newValue && newValue !== value) {
        onChange(newValue);
      }
    },
    onBlur: () => {
      // Show the time that is actually used instead of leaving cleared segments empty
      if (state.segments.some(segment => segment.isPlaceholder)) {
        state.setValue(state.value);
      }
      onBlur?.();
    },
  };
  const state = useTimeFieldState({...props, locale});
  const {fieldProps} = useTimeField(props, state, ref);

  return (
    <Field {...fieldProps} ref={ref} size={size} aria-invalid={isInvalid || undefined}>
      {state.segments.map((segment, i) => (
        <Segment key={i} segment={segment} state={state} />
      ))}
    </Field>
  );
}

function Segment({segment, state}: {segment: DateSegment; state: DateFieldState}) {
  const ref = useRef<HTMLSpanElement>(null);
  const {segmentProps} = useDateSegment(segment, state, ref);

  return (
    <SegmentText
      {...segmentProps}
      ref={ref}
      data-placeholder={segment.isPlaceholder || undefined}
    >
      {segment.text}
    </SegmentText>
  );
}

const Field = styled('div')<{size: NonNullable<TimeFieldProps['size']>}>`
  ${p => ({...p.theme.form[p.size]})}
  display: flex;
  align-items: center;
  width: 100%;
  background: ${p => p.theme.tokens.interactive.chonky.debossed.neutral.background};
  border: 1px solid ${p => p.theme.tokens.border.primary};
  box-shadow: 0 1px 0 0 ${p => p.theme.tokens.interactive.chonky.debossed.neutral.chonk}
    inset;
  color: ${p => p.theme.tokens.content.primary};
  cursor: text;
  font-variant-numeric: tabular-nums;
  white-space: pre;

  &:focus-within {
    ${p => p.theme.focusRing()}
  }

  &[aria-disabled] {
    color: ${p => p.theme.tokens.content.disabled};
    cursor: not-allowed;
    opacity: 60%;
  }

  &[aria-invalid] {
    border-color: ${p => p.theme.tokens.focus.invalid};
    box-shadow: 0 0 0 1px ${p => p.theme.tokens.focus.invalid};
  }
`;

const SegmentText = styled('span')`
  border-radius: ${p => p.theme.radius['2xs']};
  caret-color: transparent;

  /* The field shows the focus ring, the segment only shows what typing will replace */
  &:focus {
    outline: none;
    background: ${p => p.theme.tokens.interactive.transparent.accent.selected.background.active};
    color: ${p => p.theme.tokens.content.accent};
  }

  &[data-placeholder]:not(:focus) {
    color: ${p => p.theme.tokens.content.secondary};
  }
`;
