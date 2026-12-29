import {type ComponentPropsWithRef, useRef} from 'react';
import styled from '@emotion/styled';
import {useDateSegment} from '@react-aria/datepicker';
import type {DateFieldState, DateSegment} from '@react-stately/datepicker';

import type {FieldSize} from './types';

interface SegmentedFieldProps extends ComponentPropsWithRef<'div'> {
  size: FieldSize;
  state: DateFieldState;
}

/**
 * Renders the editable segments of a date or time, such as its hours and minutes.
 */
export function SegmentedField({state, ...props}: SegmentedFieldProps) {
  return (
    <Field {...props}>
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
      data-literal={segment.type === 'literal' || undefined}
      data-placeholder={segment.isPlaceholder || undefined}
    >
      {segment.text}
    </SegmentText>
  );
}

const Field = styled('div')<{size: FieldSize}>`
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

  &:not([data-literal]) {
    /* oxlint-disable-next-line @sentry/scraps/no-raw-values -- Matches native time inputs */
    padding: 0 1px;
  }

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
