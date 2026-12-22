import {
  useCallback,
  useRef,
  useState,
  type ChangeEvent,
  type KeyboardEvent,
  type SyntheticEvent,
} from 'react';
import styled from '@emotion/styled';

import {Container} from '@sentry/scraps/layout';

import {HighlightQuery} from 'sentry/components/searchSyntax/renderer';

import {
  useSearchQueryBuilderConfig,
  useSearchQueryBuilderLayout,
  useSearchQueryBuilderState,
} from './context';

interface PlainTextQueryInputProps {
  label?: string;
}

export function PlainTextQueryInput({label}: PlainTextQueryInputProps) {
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const {query, parsedQuery, dispatch, handleSearch} = useSearchQueryBuilderState();
  const {placeholder, disabled} = useSearchQueryBuilderConfig();
  const {size} = useSearchQueryBuilderLayout();
  const [cursorPosition, setCursorPosition] = useState(0);

  const setCursorPositionOnEvent = useCallback(
    (event: SyntheticEvent<HTMLTextAreaElement>) => {
      if (event.currentTarget === document.activeElement) {
        setCursorPosition(event.currentTarget.selectionStart);
      } else {
        setCursorPosition(-1);
      }
    },
    []
  );

  const onChange = useCallback(
    (e: ChangeEvent<HTMLTextAreaElement>) => {
      setCursorPositionOnEvent(e);
      dispatch({type: 'UPDATE_QUERY', query: e.target.value});
    },
    [dispatch, setCursorPositionOnEvent]
  );

  const onKeyDown = useCallback(
    (e: KeyboardEvent<HTMLTextAreaElement>) => {
      setCursorPositionOnEvent(e);

      if (e.key === 'Enter') {
        e.preventDefault();
        handleSearch(query);
      }
    },
    [handleSearch, query, setCursorPositionOnEvent]
  );

  return (
    <Container position="relative" width="100%" height="100%">
      {parsedQuery ? (
        <Highlight size={size}>
          <HighlightQuery parsedQuery={parsedQuery} cursorPosition={cursorPosition} />
        </Highlight>
      ) : null}
      <InvisibleInput
        aria-label={label}
        ref={inputRef}
        autoComplete="off"
        value={query}
        onFocus={setCursorPositionOnEvent}
        onBlur={setCursorPositionOnEvent}
        onKeyUp={setCursorPositionOnEvent}
        onKeyDown={onKeyDown}
        onChange={onChange}
        onClick={setCursorPositionOnEvent}
        onPaste={setCursorPositionOnEvent}
        spellCheck={false}
        size={size}
        placeholder={placeholder}
        disabled={disabled}
      />
    </Container>
  );
}

const Highlight = styled('div')<{size: 'small' | 'normal'}>`
  padding: ${p =>
    p.size === 'small'
      ? `${p.theme.space.sm} ${p.theme.space.md}`
      : `${p.theme.space.sm} 48px ${p.theme.space.sm} 44px`};
  width: 100%;
  height: 100%;
  user-select: none;
  white-space: pre-wrap;
  word-break: break-word;
  line-height: 24px;
  font-size: ${p => p.theme.font.size.sm};
  /* iOS Safari zooms the page when a field with text under 16px gets focus. */
  @media (hover: none) and (pointer: coarse) {
    font-size: ${p => p.theme.font.size.lg};
  }
  font-family: ${p => p.theme.font.family.mono};
`;

const InvisibleInput = styled('textarea')<{size: 'small' | 'normal'}>`
  padding: ${p =>
    p.size === 'small'
      ? `${p.theme.space.sm} ${p.theme.space.md}`
      : `${p.theme.space.sm} 48px ${p.theme.space.sm} 44px`};
  position: absolute;
  inset: 0;
  resize: none;
  outline: none;
  border: 0;
  width: 100%;
  line-height: 25px;
  margin-bottom: -1px;
  background: transparent;
  font-size: ${p => p.theme.font.size.sm};
  /* iOS Safari zooms the page when a field with text under 16px gets focus. */
  @media (hover: none) and (pointer: coarse) {
    font-size: ${p => p.theme.font.size.lg};
  }
  font-family: ${p => p.theme.font.family.mono};
  caret-color: ${p => p.theme.tokens.interactive.link.neutral.rest};
  color: transparent;

  &::selection {
    background: rgba(0, 0, 0, 0.2);
  }
  &::placeholder {
    color: ${p => p.theme.colors.gray300};
  }
  :placeholder-shown {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  [disabled] {
    color: ${p => p.theme.tokens.content.disabled};
  }
`;
