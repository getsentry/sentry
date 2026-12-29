import {Fragment, useState} from 'react';
import styled from '@emotion/styled';

import {Input} from '@sentry/scraps/input';
import {Container} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {TextOverflow} from 'sentry/components/textOverflow';
import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import type {SourceSuggestion} from 'sentry/views/settings/components/dataScrubbing/types';
import {SourceSuggestionType} from 'sentry/views/settings/components/dataScrubbing/types';
import {
  binarySuggestions,
  unarySuggestions,
} from 'sentry/views/settings/components/dataScrubbing/utils';

import {SourceSuggestionExamples} from './sourceSuggestionExamples';

// The suggestion list is capped when rendered, so keyboard navigation and
// scrolling must stay within this many items to match what's in the DOM.
const MAX_RENDERED_SUGGESTIONS = 50;

type FieldProps = {
  'aria-describedby': string;
  'aria-invalid': boolean;
  disabled: boolean;
  id: string;
  name: string;
  onBlur: () => void;
};

type Props = {
  fieldProps: FieldProps;
  isRegExMatchesSelected: boolean;
  onChange: (value: string) => void;
  suggestions: SourceSuggestion[];
  value: string;
};

type FieldValue = SourceSuggestion | SourceSuggestion[];

function getFilteredSuggestions(
  valueSuggestions: SourceSuggestion[],
  value: string,
  type: SourceSuggestionType
) {
  let valuesToBeFiltered: SourceSuggestion[] = [];

  switch (type) {
    case SourceSuggestionType.BINARY: {
      valuesToBeFiltered = binarySuggestions;
      break;
    }
    case SourceSuggestionType.VALUE: {
      valuesToBeFiltered = valueSuggestions;
      break;
    }
    case SourceSuggestionType.UNARY: {
      valuesToBeFiltered = unarySuggestions;
      break;
    }
    default: {
      valuesToBeFiltered = [...valueSuggestions, ...unarySuggestions];
    }
  }

  return valuesToBeFiltered.filter(s =>
    s.value.toLowerCase().includes(value.toLowerCase())
  );
}

function getNewSuggestions(
  valueSuggestions: SourceSuggestion[],
  fieldValues: FieldValue[]
): SourceSuggestion[] {
  const lastFieldValue = fieldValues[fieldValues.length - 1]!;
  const penultimateFieldValue = fieldValues[fieldValues.length - 2]!;

  if (Array.isArray(lastFieldValue)) {
    // recursion
    return getNewSuggestions(valueSuggestions, lastFieldValue);
  }

  if (Array.isArray(penultimateFieldValue)) {
    if (lastFieldValue?.type === 'binary') {
      // returns filtered values
      return getFilteredSuggestions(
        valueSuggestions,
        lastFieldValue?.value,
        SourceSuggestionType.VALUE
      );
    }
    // returns all binaries without any filter
    return getFilteredSuggestions(valueSuggestions, '', SourceSuggestionType.BINARY);
  }

  if (lastFieldValue?.type === 'value' && penultimateFieldValue?.type === 'unary') {
    // returns filtered values
    return getFilteredSuggestions(
      valueSuggestions,
      lastFieldValue?.value,
      SourceSuggestionType.VALUE
    );
  }

  if (lastFieldValue?.type === 'unary') {
    // returns all values without any filter
    return getFilteredSuggestions(valueSuggestions, '', SourceSuggestionType.VALUE);
  }

  if (lastFieldValue?.type === 'string' && penultimateFieldValue?.type === 'value') {
    // returns all binaries without any filter
    return getFilteredSuggestions(valueSuggestions, '', SourceSuggestionType.BINARY);
  }

  if (
    lastFieldValue?.type === 'string' &&
    penultimateFieldValue?.type === 'string' &&
    !penultimateFieldValue?.value
  ) {
    // returns all values without any filter
    return getFilteredSuggestions(valueSuggestions, '', SourceSuggestionType.STRING);
  }

  if (
    (penultimateFieldValue?.type === 'string' && !lastFieldValue?.value) ||
    (penultimateFieldValue?.type === 'value' && !lastFieldValue?.value) ||
    lastFieldValue?.type === 'binary'
  ) {
    // returns filtered binaries
    return getFilteredSuggestions(
      valueSuggestions,
      lastFieldValue?.value,
      SourceSuggestionType.BINARY
    );
  }

  return getFilteredSuggestions(
    valueSuggestions,
    lastFieldValue?.value,
    lastFieldValue?.type
  );
}

type ParsedValue = {
  activeSuggestion: number;
  fieldValues: FieldValue[];
  suggestions: SourceSuggestion[];
};

function parseValue(valueSuggestions: SourceSuggestion[], newValue: string): ParsedValue {
  const allSuggestions = [...valueSuggestions, ...unarySuggestions, ...binarySuggestions];
  const fieldValues: FieldValue[] = [];

  const splittedValue = newValue.split(' ');

  for (const value of splittedValue) {
    const lastFieldValue = fieldValues[fieldValues.length - 1]!;

    if (
      lastFieldValue &&
      !Array.isArray(lastFieldValue) &&
      !lastFieldValue.value &&
      !value
    ) {
      continue;
    }

    if (value.includes('!') && !!value.split('!')[1]) {
      const valueAfterUnaryOperator = value.split('!')[1]!;
      const selector = allSuggestions.find(s => s.value === valueAfterUnaryOperator);
      if (!selector) {
        fieldValues.push([
          unarySuggestions[0]!,
          {type: SourceSuggestionType.STRING, value: valueAfterUnaryOperator},
        ]);
        continue;
      }
      fieldValues.push([unarySuggestions[0]!, selector]);
      continue;
    }

    const selector = allSuggestions.find(s => s.value === value);
    if (selector) {
      fieldValues.push(selector);
      continue;
    }

    fieldValues.push({type: SourceSuggestionType.STRING, value});
  }

  return {
    fieldValues,
    activeSuggestion: 0,
    suggestions: getNewSuggestions(valueSuggestions, fieldValues),
  };
}

function serializeFieldValues(fieldValues: FieldValue[]) {
  const newValue: string[] = [];

  for (const fieldValue of fieldValues) {
    if (Array.isArray(fieldValue)) {
      if (fieldValue[0]?.value || fieldValue[1]?.value) {
        newValue.push(`${fieldValue[0]?.value ?? ''}${fieldValue[1]?.value ?? ''}`);
      }
      continue;
    }
    newValue.push(fieldValue.value);
  }

  return newValue.join(' ');
}

function getNewFieldValues(
  currentFieldValues: FieldValue[],
  suggestion: SourceSuggestion
): FieldValue[] {
  const fieldValues = [...currentFieldValues];
  const lastFieldValue = fieldValues[fieldValues.length - 1]!;

  if (!defined(lastFieldValue)) {
    return [suggestion];
  }

  if (Array.isArray(lastFieldValue)) {
    fieldValues[fieldValues.length - 1] = [lastFieldValue[0]!, suggestion];
    return fieldValues;
  }

  if (lastFieldValue?.type === 'unary') {
    fieldValues[fieldValues.length - 1] = [lastFieldValue, suggestion];
  }

  if (lastFieldValue?.type === 'string' && !lastFieldValue?.value) {
    fieldValues[fieldValues.length - 1] = suggestion;
    return fieldValues;
  }

  if (suggestion.type === 'value' && lastFieldValue?.value !== suggestion.value) {
    return [suggestion];
  }

  return fieldValues;
}

function scrollActiveSuggestionIntoView(node: HTMLLIElement | null) {
  node?.scrollIntoView?.({behavior: 'smooth', block: 'nearest', inline: 'start'});
}

export function SourceField({
  fieldProps,
  isRegExMatchesSelected,
  onChange,
  suggestions: suggestionsProp,
  value,
}: Props) {
  const valueSuggestions = suggestionsProp || [];
  const [parsed, setParsed] = useState(() => parseValue(valueSuggestions, value));
  const [showSuggestions, setShowSuggestions] = useState(false);
  const [prevSuggestionsProp, setPrevSuggestionsProp] = useState(suggestionsProp);

  if (prevSuggestionsProp !== suggestionsProp) {
    setPrevSuggestionsProp(suggestionsProp);
    setParsed(parseValue(valueSuggestions, value));
    setShowSuggestions(false);
  }

  const {fieldValues, suggestions, activeSuggestion} = parsed;

  const help =
    !isRegExMatchesSelected && /^\/.*\/g?$/.test(value)
      ? t("You might want to change Data Type's value to 'Regex matches'")
      : '';

  const handleChange = (newValue: string) => {
    setParsed(parseValue(valueSuggestions, newValue));
    onChange(newValue);
  };

  const handleClickSuggestionItem = (suggestion: SourceSuggestion) => {
    const newFieldValues = getNewFieldValues(fieldValues, suggestion);
    setParsed(prev => ({...prev, fieldValues: newFieldValues, activeSuggestion: 0}));
    setShowSuggestions(false);
    onChange(serializeFieldValues(newFieldValues));
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    const {key} = event;

    if (key === 'Backspace' || key === ' ') {
      setShowSuggestions(true);
      return;
    }

    if (key === 'Enter') {
      if (showSuggestions && suggestions.length > 0) {
        event.preventDefault();
        handleClickSuggestionItem(suggestions[activeSuggestion]!);
      }
      return;
    }

    if (key === 'ArrowUp') {
      if (activeSuggestion === 0) {
        return;
      }
      setParsed(prev => ({...prev, activeSuggestion: activeSuggestion - 1}));
      return;
    }

    if (key === 'ArrowDown') {
      const lastRenderedIndex =
        Math.min(suggestions.length, MAX_RENDERED_SUGGESTIONS) - 1;
      if (activeSuggestion >= lastRenderedIndex) {
        return;
      }
      setParsed(prev => ({...prev, activeSuggestion: activeSuggestion + 1}));
      return;
    }
  };

  return (
    <Container width="100%" position="relative">
      <StyledInput
        {...fieldProps}
        data-test-id="source-field"
        aria-label={t('Source')}
        placeholder={t('Enter a custom attribute, variable or header name')}
        onChange={e => handleChange(e.target.value)}
        autoComplete="off"
        value={value}
        onKeyDown={handleKeyDown}
        onBlur={fieldProps.onBlur}
        onFocus={() => setShowSuggestions(true)}
      />
      {help && (
        <Text size="sm" variant="muted">
          {help}
        </Text>
      )}
      {showSuggestions && suggestions.length > 0 && (
        <Fragment>
          <Suggestions data-test-id="source-suggestions">
            {suggestions.slice(0, MAX_RENDERED_SUGGESTIONS).map((suggestion, index) => (
              <Suggestion
                key={suggestion.value}
                ref={
                  index === activeSuggestion ? scrollActiveSuggestionIntoView : undefined
                }
                onClick={event => {
                  event.preventDefault();
                  handleClickSuggestionItem(suggestion);
                }}
                active={index === activeSuggestion}
                tabIndex={-1}
              >
                <TextOverflow>{suggestion.value}</TextOverflow>
                {suggestion.description && (
                  <SuggestionDescription>
                    (<TextOverflow>{suggestion.description}</TextOverflow>)
                  </SuggestionDescription>
                )}
                {suggestion.examples && suggestion.examples.length > 0 && (
                  <SourceSuggestionExamples
                    examples={suggestion.examples}
                    sourceName={suggestion.value}
                  />
                )}
              </Suggestion>
            ))}
          </Suggestions>
          <SuggestionsOverlay onClick={() => setShowSuggestions(false)} />
        </Fragment>
      )}
    </Container>
  );
}

const StyledInput = styled(Input)`
  z-index: 1002;
  :focus {
    outline: none;
  }
`;

const Suggestions = styled('ul')`
  position: absolute;
  width: 100%;
  padding-left: 0;
  list-style: none;
  margin-bottom: 0;
  box-shadow: 0 2px 0 rgba(37, 11, 54, 0.04);
  border: 1px solid ${p => p.theme.tokens.border.primary};
  border-radius: 0 0 ${p => p.theme.space.xs} ${p => p.theme.space.xs};
  background: ${p => p.theme.tokens.background.primary};
  top: 40px;
  left: 0;
  z-index: 1002;
  overflow: hidden;
  max-height: 200px;
  overflow-y: auto;
`;

const Suggestion = styled('li')<{active: boolean}>`
  display: grid;
  grid-template-columns: auto 1fr max-content;
  gap: ${p => p.theme.space.md};
  border-bottom: 1px solid ${p => p.theme.tokens.border.primary};
  padding: ${p => p.theme.space.md} ${p => p.theme.space.xl};
  font-size: ${p => p.theme.font.size.md};
  cursor: pointer;
  background: ${p =>
    p.active ? p.theme.tokens.background.secondary : p.theme.tokens.background.primary};
  :hover {
    background: ${p => p.theme.tokens.interactive.transparent.neutral.background.hover};
  }
  :active {
    background: ${p => p.theme.tokens.interactive.transparent.neutral.background.active};
  }
`;

const SuggestionDescription = styled('div')`
  display: flex;
  overflow: hidden;
  color: ${p => p.theme.tokens.content.secondary};
  line-height: ${p => p.theme.font.lineHeight.default};
`;

const SuggestionsOverlay = styled('div')`
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 1001;
`;
