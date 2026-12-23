import {
  Fragment,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import styled from '@emotion/styled';
import {mergeProps} from '@react-aria/utils';
import {Item, Section} from '@react-stately/collections';
import type {ListState} from '@react-stately/list';
import type {KeyboardEvent, Node} from '@react-types/shared';

import {parseNaturalLanguageToQuery} from 'sentry/components/searchQueryBuilder/askSeerCombobox/utils';
import {
  useSearchQueryBuilderAI,
  useSearchQueryBuilderConfig,
  useSearchQueryBuilderInteraction,
  useSearchQueryBuilderLayout,
  useSearchQueryBuilderState,
} from 'sentry/components/searchQueryBuilder/context';
import {useQueryBuilderGridItem} from 'sentry/components/searchQueryBuilder/hooks/useQueryBuilderGridItem';
import type {
  FieldDefinitionGetter,
  FocusOverride,
} from 'sentry/components/searchQueryBuilder/types';
import {
  collapseTextTokens,
  getFieldDefinitionForFilterKey,
  parseTokenKey,
  recentSearchTypeToLabel,
} from 'sentry/components/searchQueryBuilder/utils';
import {
  InvalidReason,
  parseSearch,
  type ParseResultToken,
  type TokenResult,
} from 'sentry/components/searchSyntax/parser';
import {TermOperator, Token} from 'sentry/components/searchSyntax/tokens';
import {t} from 'sentry/locale';
import type {TagCollection} from 'sentry/types/group';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {FieldDefinition} from 'sentry/utils/fields';
import {FieldKind, FieldValueType} from 'sentry/utils/fields/types';
import {isCtrlKeyPressed} from 'sentry/utils/isCtrlKeyPressed';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {FilterKeyItem} from './filterKeyListBox/types';
import {useFilterKeyListBox} from './filterKeyListBox/useFilterKeyListBox';
import {createConvertHumanizedItem} from './filterKeyListBox/utils';
import {SearchQueryBuilderCombobox} from './combobox';
import {InvalidTokenTooltip} from './invalidTokenTooltip';
import {useSortedFilterKeyItems} from './useSortedFilterKeyItems';
import {
  getInitialFilterText,
  itemIsSection,
  resolveFilterKey,
  useShiftFocusToChild,
} from './utils';

type SearchQueryBuilderInputProps = {
  item: Node<ParseResultToken>;
  state: ListState<ParseResultToken>;
  token: TokenResult<Token.FREE_TEXT>;
};

type SearchQueryBuilderInputInternalProps = {
  item: Node<ParseResultToken>;
  rowRef: React.RefObject<HTMLDivElement | null>;
  state: ListState<ParseResultToken>;
  token: TokenResult<Token.FREE_TEXT>;
};

function getWordAtCursorPosition(value: string, cursorPosition: number) {
  const words = value.split(' ');

  let characterCount = 0;
  for (const word of words) {
    characterCount += word.length + 1;
    if (characterCount >= cursorPosition) {
      return word;
    }
  }

  return value;
}

/**
 * Replaces the focused word (at cursorPosition) with the given text.
 */
function replaceFocusedWord(value: string, cursorPosition: number, replacement: string) {
  const words = value.split(' ');

  let characterCount = 0;
  for (const word of words) {
    characterCount += word.length + 1;
    if (characterCount >= cursorPosition) {
      return (
        value.slice(0, characterCount - word.length - 1).trim() +
        ` ${replacement} ` +
        value.slice(characterCount).trim()
      ).trim();
    }
  }

  return value;
}

/**
 * Replaces the focused word (at cursorPosition) with the selected filter key.
 *
 * Example:
 * replaceFocusedWordWithFilter('before brow after', 9, 'browser.name') => 'before browser.name: after'
 */
function replaceFocusedWordWithFilter(
  value: string,
  cursorPosition: number,
  key: string,
  getFieldDefinition: FieldDefinitionGetter,
  negated = false
) {
  // A negated filter always reads as "is not", so skip the default comparison
  const filterText = getInitialFilterText(
    key,
    getFieldDefinition(key),
    negated ? TermOperator.DEFAULT : undefined
  );
  return replaceFocusedWord(
    value,
    cursorPosition,
    negated ? `!${filterText}` : filterText
  );
}

const NUMERIC_COMPARISON_VALUE_TYPES = new Set<FieldValueType>([
  FieldValueType.INTEGER,
  FieldValueType.NUMBER,
  FieldValueType.CURRENCY,
  FieldValueType.DURATION,
  FieldValueType.SIZE,
  FieldValueType.PERCENTAGE,
]);

const COMPARISON_SHORTCUT_OPERATORS = [
  TermOperator.GREATER_THAN,
  TermOperator.LESS_THAN,
  TermOperator.EQUAL,
] as const;

function getNumericComparisonFilterShortcut({
  value,
  cursorPosition,
  getSuggestedFilterKey,
  getFieldDefinition,
  filterKeys,
}: {
  cursorPosition: number;
  filterKeys: TagCollection;
  getFieldDefinition: FieldDefinitionGetter;
  getSuggestedFilterKey: (key: string) => string | null;
  value: string;
}) {
  const word = getWordAtCursorPosition(value, cursorPosition);
  const operator = COMPARISON_SHORTCUT_OPERATORS.find(op => word.endsWith(op));

  if (!operator) {
    return null;
  }

  const key = word.slice(0, -operator.length);
  if (!key || key.endsWith('!')) {
    return null;
  }

  const filterKey = getSuggestedFilterKey(key) ?? key;
  const fieldDefinition = getFieldDefinitionForFilterKey(
    filterKey,
    getFieldDefinition,
    filterKeys
  );
  const valueType = fieldDefinition?.valueType;
  if (
    !fieldDefinition ||
    fieldDefinition.kind === FieldKind.FUNCTION ||
    !valueType ||
    !NUMERIC_COMPARISON_VALUE_TYPES.has(valueType)
  ) {
    return null;
  }

  return {
    fieldDefinition,
    filterKey,
    operator,
    text: replaceFocusedWord(
      value,
      cursorPosition,
      getInitialFilterText(filterKey, fieldDefinition, operator)
    ),
  };
}

function countPreviousItemsOfType({
  state,
  type,
}: {
  state: ListState<ParseResultToken>;
  type: Token;
}) {
  const itemKeys = [...state.collection.getKeys()];
  const focusedKey = state.selectionManager.focusedKey;
  if (!focusedKey) {
    return 0;
  }
  const currentIndex = itemKeys.indexOf(focusedKey);

  return itemKeys.slice(0, currentIndex).reduce<number>((count, next) => {
    if (next.toString().includes(type)) {
      return count + 1;
    }
    return count;
  }, 0);
}

function calculateNextFocusForFilter(
  state: ListState<ParseResultToken>,
  definition: FieldDefinition | null
): FocusOverride {
  const numPreviousFilterItems = countPreviousItemsOfType({state, type: Token.FILTER});

  let part: FocusOverride['part'] = 'value';
  if (definition?.kind === FieldKind.FUNCTION && definition.parameters?.length) {
    part = 'key';
  }

  return {itemKey: `${Token.FILTER}:${numPreviousFilterItems}`, part};
}

function calculateNextFocusForInsertedToken(item: Node<ParseResultToken>): FocusOverride {
  const {index} = parseTokenKey(item.key.toString());

  return {itemKey: `${Token.FREE_TEXT}:${index + 1}`};
}

function calculateNextFocusForCommittedCustomValue({
  value,
  currentFocusedKey,
}: {
  currentFocusedKey: string;
  value: string;
}): FocusOverride | undefined {
  const {tokenType, index} = parseTokenKey(currentFocusedKey.toString());

  const parsedText = collapseTextTokens(parseSearch(value));
  const numFreeTextTokens = Math.max(
    parsedText?.filter((token: any) => token.type === Token.FREE_TEXT).length ?? 0
  );

  // We always expect there to be at least one free text token, so we subtract one
  // to get the index of the next token to focus.
  const diff = Math.max(0, numFreeTextTokens - 1);

  if (diff <= 0) {
    return undefined;
  }

  return {itemKey: `${tokenType}:${index + diff}`};
}

function shouldHideInvalidTooltip({
  token,
  inputValue,
  isOpen,
}: {
  inputValue: string;
  isOpen: boolean;
  token: TokenResult<Token.FREE_TEXT>;
}) {
  if (!token.invalid || isOpen) {
    return true;
  }

  switch (token.invalid.type) {
    case InvalidReason.FREE_TEXT_NOT_ALLOWED:
      return inputValue === '';
    case InvalidReason.WILDCARD_NOT_ALLOWED:
      return !inputValue.includes('*');
    default:
      return false;
  }
}

// Because the text input may be larger than the actual text, we use a hidden div
// with the same text content to measure the width of the text. This is used for
// centering the invalid tooltip, as well as for placing the selection background.
function HiddenText({
  token,
  state,
  item,
  inputValue,
  isOpen,
}: {
  inputValue: string;
  isOpen: boolean;
  item: Node<ParseResultToken>;
  state: ListState<ParseResultToken>;
  token: TokenResult<Token.FREE_TEXT>;
}) {
  return (
    <PositionedTooltip
      state={state}
      token={token}
      item={item}
      forceVisible={
        shouldHideInvalidTooltip({token, inputValue, isOpen}) ? false : undefined
      }
      skipWrapper={false}
    >
      <InvisibleText aria-hidden data-hidden-text>
        {inputValue}
      </InvisibleText>
    </PositionedTooltip>
  );
}

/**
 * Best-effort local conversion of "humanized ESQ" into a real ESQ query.
 * Runs on every keystroke; returns null when the feature is off or the input
 * isn't cleanly invertible, so the existing Seer path is left unchanged.
 */
function useHumanizedEsqSuggestion(
  filterKeys: TagCollection,
  inputValue: string
): string | null {
  const organization = useOrganization();
  const hasHumanizedEsq = organization.features.includes(
    'search-query-builder-humanized-esq'
  );

  return useMemo(() => {
    if (!hasHumanizedEsq) {
      return null;
    }
    const trimmed = inputValue.trim();
    if (!trimmed) {
      return null;
    }
    const esq = parseNaturalLanguageToQuery(trimmed, key => Boolean(filterKeys[key]));
    return esq && esq !== trimmed ? esq : null;
  }, [hasHumanizedEsq, inputValue, filterKeys]);
}

function SearchQueryBuilderInputInternal({
  item,
  token,
  state,
  rowRef,
}: SearchQueryBuilderInputInternalProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const restoreFocusAfterBlurRef = useRef(false);
  const trimmedTokenValue = token.text.trim();
  const [isOpen, setIsOpen] = useState(false);
  const [isFocused, setIsFocused] = useState(false);
  const [inputValue, setInputValue] = useState(trimmedTokenValue);
  const [selectionIndex, setSelectionIndex] = useState(0);

  const organization = useOrganization();
  const enableNumberOperatorConversion = organization.features.includes(
    'search-query-builder-number-operator-conversion'
  );

  const updateSelectionIndex = useCallback(() => {
    setSelectionIndex(inputRef.current?.selectionStart ?? 0);
  }, []);

  const filterValue = getWordAtCursorPosition(inputValue, selectionIndex);

  const {committedQuery, query, dispatch, handleSearch} = useSearchQueryBuilderState();
  const {
    filterKeys,
    getFieldDefinition,
    getSuggestedFilterKey,
    placeholder,
    searchSource,
    recentSearches,
    replaceRawSearchKeys,
  } = useSearchQueryBuilderConfig();
  const {currentInputValueRef} = useSearchQueryBuilderLayout();
  const {
    defaultToAskSeerOnFreeTextSearch,
    setAutoSubmitFromCurrentQuery,
    setAutoSubmitSeer,
    setDisplayAskSeer,
  } = useSearchQueryBuilderAI();
  const {consumeReopenDropdownOnQueryClear, reopenDropdownOnQueryClear} =
    useSearchQueryBuilderInteraction();

  const resetInputValue = useCallback(() => {
    setInputValue(trimmedTokenValue);
    updateSelectionIndex();
  }, [trimmedTokenValue, updateSelectionIndex]);

  // Keep the trailing input ready for the next filter. The gaps between
  // filters only need suggestions while focused or showing their menu.
  const showSuggestions =
    isOpen || isFocused || state.collection.getLastKey() === item.key;
  const {customMenu, sectionItems, maxOptions, onKeyDownCapture} = useFilterKeyListBox({
    enabled: showSuggestions,
    filterValue,
  });
  const {
    items: sortedFilteredItems,
    isLoading: isLoadingFilterKeys,
    hiddenTags,
  } = useSortedFilterKeyItems({
    enabled: showSuggestions,
    filterValue,
    inputValue,
    includeSuggestions: true,
    maxOptions,
  });

  const humanizedEsqSuggestion = useHumanizedEsqSuggestion(filterKeys, inputValue);

  // A valid conversion must surface the Convert row in the flat list. When the
  // input ends in a space the word-at-cursor is empty, which would otherwise
  // swap in the exploration menu and hide the row — so suppress that menu while
  // we have a suggestion (the user is finishing a query, not browsing keys).
  const effectiveCustomMenu = humanizedEsqSuggestion ? undefined : customMenu;
  const baseItems = effectiveCustomMenu ? sectionItems : sortedFilteredItems;
  const items = humanizedEsqSuggestion
    ? [createConvertHumanizedItem(humanizedEsqSuggestion), ...baseItems]
    : baseItems;
  const shouldReopenDropdownOnFocus =
    reopenDropdownOnQueryClear && query === '' && trimmedTokenValue === '';
  const hasFilter = [...state.collection].some(collectionItem => {
    const collectionValue = collectionItem.value;
    return collectionValue?.type === Token.FILTER;
  });

  useLayoutEffect(() => {
    // React Aria only restores focus when the collection's focused key changes. A raw
    // text blur updates this token in place, so restore the input focus explicitly.
    if (restoreFocusAfterBlurRef.current && inputRef.current) {
      restoreFocusAfterBlurRef.current = false;
      inputRef.current.focus();
    }
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [trimmedTokenValue]);

  useEffect(() => {
    if (shouldReopenDropdownOnFocus && inputRef.current === document.activeElement) {
      consumeReopenDropdownOnQueryClear();
      setIsOpen(true);
    }
  }, [shouldReopenDropdownOnFocus, consumeReopenDropdownOnQueryClear]);

  // When token value changes, reset the input value
  const [prevValue, setPrevValue] = useState(inputValue);
  if (trimmedTokenValue !== prevValue) {
    setPrevValue(trimmedTokenValue);
    setInputValue(trimmedTokenValue);
  }

  // Update the ref when inputValue changes for ask seer
  useEffect(() => {
    currentInputValueRef.current = inputValue;
  }, [inputValue, currentInputValueRef]);

  const onKeyDown = useCallback(
    (e: KeyboardEvent) => {
      updateSelectionIndex();

      // Default combobox behavior stops events from propagating outside of input
      // Certain keys like ctrl+z and ctrl+a are handled in useQueryBuilderGrid()
      // so we need to continue propagation for those.
      if (isCtrlKeyPressed(e)) {
        if (e.key === 'z') {
          // First let native undo behavior take place, but once that is done
          // allow the event to propagate so that the grid can handle it.
          if (inputValue === trimmedTokenValue) {
            e.continuePropagation();
          }
        } else if (e.key === 'a') {
          e.continuePropagation();
        }
      }

      // At start and pressing backspace, focus the previous full token
      if (
        e.currentTarget.selectionStart === 0 &&
        e.currentTarget.selectionEnd === 0 &&
        e.key === 'Backspace'
      ) {
        if (state.collection.getKeyBefore(item.key)) {
          state.selectionManager.setFocusedKey(state.collection.getKeyBefore(item.key));
        }
      }

      // At end and pressing delete, focus the next full token
      if (
        e.currentTarget.selectionStart === e.currentTarget.value.length &&
        e.currentTarget.selectionEnd === e.currentTarget.value.length &&
        e.key === 'Delete'
      ) {
        if (state.collection.getKeyAfter(item.key)) {
          state.selectionManager.setFocusedKey(state.collection.getKeyAfter(item.key));
        }
      }
    },
    [
      inputValue,
      item.key,
      state.collection,
      state.selectionManager,
      trimmedTokenValue,
      updateSelectionIndex,
    ]
  );

  const onPaste = useCallback(
    (e: React.ClipboardEvent<HTMLInputElement>) => {
      const {selectionStart, selectionEnd} = inputRef.current ?? {};
      const currentText = inputRef.current?.value ?? '';

      const allTextSelected = selectionStart === 0 && selectionEnd === currentText.length;

      // If there is text and there is a custom selection, use default paste behavior
      if (currentText.trim() && !allTextSelected) {
        return;
      }

      // Otherwise, we want to parse the clipboard text and replace the current token with it
      e.preventDefault();
      e.stopPropagation();

      const clipboardText = e.clipboardData
        .getData('text/plain')
        .replace('\n', '')
        .trim();

      const comparisonShortcut = getNumericComparisonFilterShortcut({
        value: clipboardText,
        cursorPosition: clipboardText.length,
        getSuggestedFilterKey,
        getFieldDefinition,
        filterKeys,
      });

      if (enableNumberOperatorConversion && comparisonShortcut) {
        dispatch({
          type: 'UPDATE_FREE_TEXT_ON_COLON',
          tokens: [token],
          text: comparisonShortcut.text,
          focusOverride: calculateNextFocusForFilter(
            state,
            comparisonShortcut.fieldDefinition
          ),
          shouldCommitQuery: false,
        });
        resetInputValue();
        return;
      }

      dispatch({
        type: 'REPLACE_TOKENS_WITH_TEXT_ON_PASTE',
        tokens: [token],
        text: clipboardText,
      });
      resetInputValue();
    },
    [
      dispatch,
      enableNumberOperatorConversion,
      filterKeys,
      getFieldDefinition,
      getSuggestedFilterKey,
      resetInputValue,
      state,
      token,
    ]
  );

  const onClick = useCallback(() => {
    updateSelectionIndex();
  }, [updateSelectionIndex]);

  const renderItem = useCallback(
    (keyItem: FilterKeyItem) =>
      itemIsSection(keyItem) ? (
        <Section title={keyItem.label} key={keyItem.key}>
          {keyItem.options.map(child => (
            <Item {...child} key={child.key}>
              {child.label}
            </Item>
          ))}
        </Section>
      ) : (
        <Item {...keyItem} key={keyItem.key}>
          {keyItem.label}
        </Item>
      ),
    []
  );

  return (
    <Fragment>
      <HiddenText
        token={token}
        state={state}
        item={item}
        inputValue={inputValue}
        isOpen={isOpen}
      />
      <SearchQueryBuilderCombobox
        customMenu={effectiveCustomMenu}
        ref={inputRef}
        items={items}
        isLoading={isLoadingFilterKeys}
        placeholder={query === '' ? placeholder : undefined}
        onOptionSelected={option => {
          if (option.type === 'recent-query') {
            dispatch({
              type: 'UPDATE_QUERY',
              query: option.value,
              focusOverride: {itemKey: 'end'},
            });
            return;
          }

          if (option.type === 'convert-humanized') {
            // Replace only the focused free-text token with the converted ESQ,
            // leaving any other filters/tokens in the query intact.
            dispatch({
              type: 'UPDATE_FREE_TEXT_ON_SELECT',
              tokens: [token],
              text: option.value,
              shouldCommitQuery: true,
              focusOverride: calculateNextFocusForInsertedToken(item),
            });
            resetInputValue();
            return;
          }

          if (option.type === 'logic-filter') {
            dispatch({
              type: 'UPDATE_FREE_TEXT_ON_SELECT',
              tokens: [token],
              text: option.value,
              shouldCommitQuery: true,
              focusOverride: calculateNextFocusForInsertedToken(item),
            });
            resetInputValue();
            return;
          }

          if (option.type === 'raw-search') {
            dispatch({
              type: 'UPDATE_FREE_TEXT_ON_SELECT',
              tokens: [token],
              text: option.value,
              shouldCommitQuery: true,
            });
            resetInputValue();
            return;
          }

          if (option.type === 'filter-value' && option.textValue) {
            dispatch({
              type: 'UPDATE_FREE_TEXT_ON_SELECT',
              tokens: [token],
              text: replaceFocusedWord(inputValue, selectionIndex, option.textValue),
              focusOverride: calculateNextFocusForInsertedToken(item),
              shouldCommitQuery: true,
            });
            resetInputValue();
            return;
          }

          if (option.type === 'raw-search-filter-is-value' && option.textValue) {
            dispatch({
              type: 'UPDATE_FREE_TEXT_ON_SELECT',
              tokens: [token],
              text: option.textValue,
              focusOverride: calculateNextFocusForInsertedToken(item),
              shouldCommitQuery: true,
            });
            resetInputValue();
            return;
          }

          const value = option.value;

          dispatch({
            type: 'UPDATE_FREE_TEXT_ON_SELECT',
            tokens: [token],
            text: replaceFocusedWordWithFilter(
              inputValue,
              selectionIndex,
              value,
              getFieldDefinition
            ),
            focusOverride: calculateNextFocusForFilter(state, getFieldDefinition(value)),
            shouldCommitQuery: false,
          });
          resetInputValue();
          const selectedKey = Object.hasOwn(filterKeys, value)
            ? filterKeys[value]
            : undefined;
          trackAnalytics('search.key_autocompleted', {
            organization,
            search_type: recentSearchTypeToLabel(recentSearches),
            search_source: searchSource,
            item_name: value,
            item_kind: selectedKey?.kind ?? FieldKind.FIELD,
            item_value_type:
              getFieldDefinition(value)?.valueType ?? FieldValueType.STRING,
            filtered: Boolean(filterValue),
            new_experience: true,
          });
        }}
        onCustomValueBlurred={(value, event) => {
          const focusOverride = calculateNextFocusForCommittedCustomValue({
            currentFocusedKey: item.key.toString(),
            value,
          });
          if (event) {
            setIsFocused(false);
            restoreFocusAfterBlurRef.current = Boolean(
              replaceRawSearchKeys?.length &&
              !focusOverride &&
              !event.relatedTarget &&
              value.trim() !== trimmedTokenValue
            );
          }
          dispatch({
            type: 'UPDATE_FREE_TEXT_ON_BLUR',
            tokens: [token],
            text: value,
            focusOverride,
            shouldCommitQuery: false,
          });
          resetInputValue();
        }}
        onCustomValueCommitted={value => {
          if (
            defaultToAskSeerOnFreeTextSearch &&
            value.trim().split(/\s+/).length >= 2 &&
            !hasFilter
          ) {
            setAutoSubmitFromCurrentQuery(true);
            setAutoSubmitSeer(true);
            setDisplayAskSeer(true);
            return;
          }

          // if we haven't changed anything, just search
          if (value.trim() === trimmedTokenValue) {
            if (query === committedQuery) {
              handleSearch(query);
            } else {
              dispatch({type: 'COMMIT_QUERY'});
            }
            return;
          }

          // Otherwise, commit the query (which will trigger a search)
          dispatch({
            type: 'UPDATE_FREE_TEXT_ON_COMMIT',
            tokens: [token],
            text: value,
            focusOverride: calculateNextFocusForCommittedCustomValue({
              currentFocusedKey: item.key.toString(),
              value,
            }),
            shouldCommitQuery: true,
          });
          resetInputValue();
        }}
        onExit={() => {
          if (inputValue !== token.value.trim()) {
            dispatch({
              type: 'UPDATE_FREE_TEXT_ON_EXIT',
              tokens: [token],
              text: inputValue,
              shouldCommitQuery: false,
            });
            resetInputValue();
          }
        }}
        inputValue={inputValue}
        token={token}
        inputLabel={t('Add a search term')}
        onInputChange={e => {
          // Parse text to see if this keystroke would have created any tokens.
          // Add a trailing quote in case the user wants to wrap with quotes.
          const rawValue = e.target.value;
          const parsedText = parseSearch(rawValue + '"');

          const parenIndex =
            parsedText?.findIndex(
              textToken =>
                textToken.type === Token.L_PAREN || textToken.type === Token.R_PAREN
            ) ?? -1;

          if (parenIndex > -1) {
            // There's a chance they're trying to type a function.
            // If so we should autocomplete it as a function.
            const paren = parsedText![parenIndex]!;
            if (paren.type === Token.L_PAREN) {
              const maybeSpaces = parsedText![parenIndex - 1];
              const maybeFunction = parsedText![parenIndex - 2];
              if (
                maybeSpaces?.type === Token.SPACES &&
                maybeSpaces.value === '' &&
                maybeFunction?.type === Token.FREE_TEXT &&
                getFieldDefinition(maybeFunction.value)?.kind === FieldKind.FUNCTION
              ) {
                dispatch({
                  type: 'UPDATE_FREE_TEXT_ON_FUNCTION',
                  tokens: [token],
                  text: replaceFocusedWordWithFilter(
                    inputValue,
                    selectionIndex,
                    filterValue,
                    getFieldDefinition
                  ),
                  focusOverride: calculateNextFocusForFilter(
                    state,
                    getFieldDefinition(filterValue)
                  ),
                  shouldCommitQuery: false,
                });
                resetInputValue();
                return;
              }
            }

            // It's not a function so treat it as just a parenthesis
            dispatch({
              type: 'UPDATE_FREE_TEXT_ON_PARENTHESIS',
              tokens: [token],
              text: e.target.value,
              focusOverride: calculateNextFocusForInsertedToken(item),
              shouldCommitQuery: false,
            });
            resetInputValue();
            return;
          }

          const cursorPosition = e.target.selectionStart ?? rawValue.length;
          const comparisonShortcut = getNumericComparisonFilterShortcut({
            value: rawValue,
            cursorPosition,
            getSuggestedFilterKey,
            getFieldDefinition,
            filterKeys,
          });

          if (enableNumberOperatorConversion && comparisonShortcut) {
            const {fieldDefinition, filterKey, text} = comparisonShortcut;
            const key = filterKeys[filterKey];
            dispatch({
              type: 'UPDATE_FREE_TEXT_ON_COLON',
              tokens: [token],
              text,
              focusOverride: calculateNextFocusForFilter(state, fieldDefinition),
              shouldCommitQuery: false,
            });
            resetInputValue();
            trackAnalytics('search.key_manually_typed', {
              organization,
              search_type: recentSearchTypeToLabel(recentSearches),
              search_source: searchSource,
              item_name: filterKey,
              item_kind: key?.kind ?? FieldKind.FIELD,
              item_value_type: fieldDefinition.valueType ?? FieldValueType.STRING,
              new_experience: true,
            });
            return;
          }

          const typedFilter = parsedText?.find(
            (textToken): textToken is TokenResult<Token.FILTER> =>
              textToken.type === Token.FILTER &&
              `${textToken.negated ? '!' : ''}${textToken.key.text}` === filterValue
          );

          if (typedFilter) {
            // The key text leaves out the `!`, so `!key:` gets the same field
            // definition as `key:`
            const filterKey = resolveFilterKey({
              key: typedFilter.key.text,
              filterKeys,
              getSuggestedFilterKey,
              loadedItems: sortedFilteredItems,
              hiddenTags,
            });
            const key = Object.hasOwn(filterKeys, filterKey)
              ? filterKeys[filterKey]
              : undefined;
            dispatch({
              type: 'UPDATE_FREE_TEXT_ON_COLON',
              tokens: [token],
              text: replaceFocusedWordWithFilter(
                inputValue,
                selectionIndex,
                filterKey,
                getFieldDefinition,
                typedFilter.negated
              ),
              focusOverride: calculateNextFocusForFilter(
                state,
                getFieldDefinition(filterKey)
              ),
              shouldCommitQuery: false,
            });
            resetInputValue();
            trackAnalytics('search.key_manually_typed', {
              organization,
              search_type: recentSearchTypeToLabel(recentSearches),
              search_source: searchSource,
              item_name: filterKey,
              item_kind: key?.kind ?? FieldKind.FIELD,
              item_value_type:
                getFieldDefinition(filterKey)?.valueType ?? FieldValueType.STRING,
              new_experience: true,
            });
            return;
          }

          setInputValue(e.target.value);
          setSelectionIndex(e.target.selectionStart ?? 0);
        }}
        onKeyDown={onKeyDown}
        onKeyDownCapture={onKeyDownCapture}
        onOpenChange={setIsOpen}
        onSearchQueryClear={() => setInputValue('')}
        openOnFocus={shouldReopenDropdownOnFocus}
        onFocus={() => {
          setIsFocused(true);
          if (shouldReopenDropdownOnFocus) {
            consumeReopenDropdownOnQueryClear();
          }
        }}
        tabIndex={item.key === state.selectionManager.focusedKey ? 0 : -1}
        maxOptions={maxOptions}
        onPaste={onPaste}
        shouldFilterResults={false}
        shouldCloseOnInteractOutside={el => {
          if (rowRef.current?.contains(el)) {
            return false;
          }
          return true;
        }}
        onClick={onClick}
        data-test-id={
          state.collection.getLastKey() === item.key ? 'query-builder-input' : undefined
        }
      >
        {/* `useComboBoxState` inside the combo box component eagerly iterates
        `children`, which can be very slow if there are many items. If the combo
        box is not even open, do not pass any `children`. This prevents the
        combo box from iterating anything while it's closed, which improves
        render performance when the combo box is closed. */}
        {isOpen ? renderItem : null}
      </SearchQueryBuilderCombobox>
    </Fragment>
  );
}

/**
 * Takes a freeText token and renders a combobox which can be used for modifying
 * the text value or creating new filters.
 */
export function SearchQueryBuilderFreeText({
  token,
  state,
  item,
}: SearchQueryBuilderInputProps) {
  const ref = useRef<HTMLDivElement>(null);

  const {rowProps, gridCellProps} = useQueryBuilderGridItem(item, state, ref);
  const {shiftFocusProps} = useShiftFocusToChild(item, state);

  const isInvalid = Boolean(token.invalid);

  // The empty slot before a leading filter takes no room until it has focus, so
  // the first row of a wrapped query starts where the later rows do.
  const isEmptyLeadingSlot =
    state.collection.getFirstKey() === item.key &&
    state.collection.getLastKey() !== item.key &&
    token.value.trim() === '';

  return (
    <Row
      {...mergeProps(rowProps, shiftFocusProps)}
      ref={ref}
      tabIndex={-1}
      aria-invalid={isInvalid}
      data-empty-leading-slot={isEmptyLeadingSlot ? 'true' : undefined}
    >
      <GridCell {...gridCellProps} onClick={e => e.stopPropagation()}>
        <SearchQueryBuilderInputInternal
          item={item}
          state={state}
          token={token}
          rowRef={ref}
        />
      </GridCell>
    </Row>
  );
}

const Row = styled('div')`
  position: relative;
  display: flex;
  align-items: stretch;
  height: 24px;
  max-width: 100%;

  &:last-child {
    flex-grow: 1;
  }

  &[data-empty-leading-slot='true']:not(:focus-within) {
    width: 0;
    min-width: 0;
    overflow: hidden;
  }

  &[aria-invalid='true'] {
    input {
      color: ${p => p.theme.colors.red500};
    }
  }

  &[aria-selected='true'] {
    [data-hidden-text='true']::before {
      content: '';
      position: absolute;
      left: ${p => p.theme.space.xs};
      right: ${p => p.theme.space.xs};
      top: 0;
      bottom: 0;
      background-color: ${p => p.theme.colors.gray100};
    }
  }
`;

const GridCell = styled('div')`
  position: relative;
  display: flex;
  align-items: stretch;
  height: 100%;
  width: 100%;

  input {
    padding: 0 ${p => p.theme.space.xs};
    min-width: 9px;
    width: 100%;
  }
`;

const PositionedTooltip = styled(InvalidTokenTooltip)`
  position: absolute;
  top: 0;
  left: 0;
  height: 100%;
`;

const InvisibleText = styled('div')`
  position: relative;
  color: transparent;
  padding: 0 ${p => p.theme.space.xs};
  min-width: 9px;
  height: 100%;
`;
