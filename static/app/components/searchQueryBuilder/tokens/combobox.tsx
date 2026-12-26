import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  type FocusEvent,
  type MouseEventHandler,
  type ReactNode,
} from 'react';
import {createPortal} from 'react-dom';
import styled from '@emotion/styled';
import {autoUpdate, offset, useFloating} from '@floating-ui/react-dom';
import {type AriaComboBoxProps} from '@react-aria/combobox';
import {type AriaListBoxOptions} from '@react-aria/listbox';
import {ariaHideOutside} from '@react-aria/overlays';
import {mergeRefs} from '@react-aria/utils';
import {useComboBoxState, type ComboBoxState} from '@react-stately/combobox';
import type {CollectionChildren, Key, KeyboardEvent} from '@react-types/shared';

import {
  getDisabledOptions,
  getHiddenOptions,
  ListBox,
} from '@sentry/scraps/compactSelect';
import type {SelectKey, SelectOptionOrSectionWithKey} from '@sentry/scraps/compactSelect';
import {matchesKeyboardEvent} from '@sentry/scraps/hotkey';
import {Input, useAutosizeInput} from '@sentry/scraps/input';
import {Flex, Container} from '@sentry/scraps/layout';
import {focusMenuItemDetails} from '@sentry/scraps/menu';
import {Overlay} from '@sentry/scraps/overlay';
import {flipOverlay, shiftOverlay} from '@sentry/scraps/overlayPositioning';
import {useOverlay} from '@sentry/scraps/useOverlay';

import {COMMAND_PALETTE_HOTKEYS} from 'sentry/components/commandPalette/constants';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {OpenAskSeerButton} from 'sentry/components/searchQueryBuilder/askSeer/openAskSeerButton';
import {
  useSearchQueryBuilderAI,
  useSearchQueryBuilderConfig,
  useSearchQueryBuilderLayout,
  useSearchQueryBuilderState,
} from 'sentry/components/searchQueryBuilder/context';
import {Token, type TokenResult} from 'sentry/components/searchSyntax/parser';
import {
  isQueryBuilderPanelChrome,
  withPanelOverlayProps,
} from 'sentry/components/tokenizedInput/token/comboBoxLayout';
import {defined} from 'sentry/utils/defined';
import {isCtrlKeyPressed} from 'sentry/utils/isCtrlKeyPressed';

import {useSearchTokenCombobox} from './useSearchTokenCombobox';
import {findItemInSections, itemIsSection} from './utils';

type SearchQueryBuilderComboboxProps<T extends SelectOptionOrSectionWithKey<string>> = {
  children: CollectionChildren<T>;
  inputLabel: string;
  inputValue: string;
  items: T[];
  /**
   * Called when the input is blurred.
   * Passes the current input value and blur event.
   */
  onCustomValueBlurred: (value: string, event?: FocusEvent<HTMLInputElement>) => void;
  /**
   * Called when the user commits a value with the enter key.
   * Passes the current input value.
   */
  onCustomValueCommitted: (value: string) => void;
  /**
   * Called when the user selects an option from the dropdown.
   * Passes the selected option.
   */
  onOptionSelected: (option: T) => void;
  token: TokenResult<Token>;
  autoFocus?: boolean;
  /**
   * Display an entirely custom menu.
   */
  customMenu?: CustomComboboxMenu<T>;
  ['data-test-id']?: string;
  /**
   * If the combobox has additional information to display, passing JSX
   * to this prop will display it in an overlay at the top left position.
   */
  description?: ReactNode;
  filterValue?: string;
  /**
   * Whether the combobox is loading async items.
   * When true, a loading indicator will be displayed in the dropdown.
   */
  isLoading?: boolean;
  /**
   * When passing `isOpen`, the open state is controlled by the parent.
   */
  isOpen?: boolean;
  /**
   * Keep the menu open after selecting an option, such as a filter key that still
   * needs a value.
   */
  keepMenuOpenOnSelect?: (option: T) => boolean;
  /**
   * Element kept visible to screen readers (alongside the input and popover)
   * while the menu is open. Use for content rendered next to the input, e.g.
   * value chips, which `ariaHideOutside` would otherwise hide.
   */
  keepVisibleRef?: React.RefObject<HTMLElement | null>;
  maxOptions?: number;
  onClick?: (e: React.MouseEvent) => void;
  /**
   * Called when the user explicitly closes the combobox with the escape key.
   */
  onExit?: () => void;
  onFocus?: (e: React.FocusEvent<HTMLInputElement>) => void;
  onInputChange?: React.ChangeEventHandler<HTMLInputElement>;
  onKeyDown?: (e: KeyboardEvent, extra: {state: ComboBoxState<T>}) => void;
  onKeyDownCapture?: (
    e: React.KeyboardEvent<HTMLInputElement>,
    extra: {state: ComboBoxState<T>}
  ) => void;
  onKeyUp?: (e: KeyboardEvent) => void;
  onOpenChange?: (newOpenState: boolean) => void;
  onPaste?: (e: React.ClipboardEvent<HTMLInputElement>) => void;
  onSearchQueryClear?: () => void;
  openOnFocus?: boolean;
  placeholder?: string;
  ref?: React.Ref<HTMLInputElement>;
  /**
   * Renders the input's value in an overlay drawn on top of the input, whose own
   * text is hidden. Use to style the value beyond what an input can render.
   */
  renderInputValue?: (value: string) => ReactNode;
  /**
   * Function to determine whether the menu should close when interacting with
   * other elements.
   */
  shouldCloseOnInteractOutside?: (interactedElement: Element) => boolean;
  /**
   * Whether the menu should filter results based on the filterValue.
   * Disable if the filtering should be handled by the caller.
   */
  shouldFilterResults?: boolean;
  tabIndex?: number;
};

type OverlayProps = ReturnType<typeof useOverlay>['overlayProps'];

export type CustomComboboxMenuProps<T> = {
  askSeerButtonRef: React.RefObject<HTMLButtonElement | null>;
  filterValue: string;
  hiddenOptions: Set<SelectKey>;
  isOpen: boolean;
  listBoxProps: AriaListBoxOptions<T>;
  listBoxRef: React.RefObject<HTMLUListElement | null>;
  onTabForward: () => void;
  overlayProps: OverlayProps;
  popoverRef: React.RefObject<HTMLDivElement | null>;
  state: ComboBoxState<T>;
  portalTarget?: HTMLElement | null;
};

export type CustomComboboxMenu<T> = (
  props: CustomComboboxMenuProps<T>
) => React.ReactNode;

const DESCRIPTION_MIDDLEWARE = [
  offset({crossAxis: -12, mainAxis: 8}),
  flipOverlay(),
  shiftOverlay(),
];

const MENU_OFFSET: [number, number] = [-12, 12];
const MENU_FLIP_OPTIONS = {
  // We don't want the menu to ever flip to the other side of the input.
  fallbackPlacements: [],
};

function menuIsOpen({
  state,
  hiddenOptions,
  totalOptions,
  hasCustomMenu,
  isOpen,
  isLoading,
}: {
  hiddenOptions: Set<SelectKey>;
  state: ComboBoxState<any>;
  totalOptions: number;
  hasCustomMenu?: boolean;
  isLoading?: boolean;
  isOpen?: boolean;
}) {
  const openState = isOpen ?? state.isOpen;

  if (hasCustomMenu) {
    return openState;
  }

  // Keep the menu open when loading so the loading indicator is visible
  if (isLoading) {
    return openState;
  }

  // When a custom menu is not being displayed and we aren't loading anything,
  // only show when there is something to select from.
  return openState && totalOptions > hiddenOptions.size;
}

function useComboboxItems<T extends SelectOptionOrSectionWithKey<string>>({
  items,
  filterValue,
  hasStaticChildren,
  maxOptions,
  shouldFilterResults,
}: {
  filterValue: string;
  hasStaticChildren: boolean;
  items: T[];
  maxOptions?: number;
  shouldFilterResults?: boolean;
}) {
  return useMemo(() => {
    const {hidden: hiddenOptions} = getHiddenOptions(
      items,
      shouldFilterResults ? filterValue : '',
      maxOptions
    );

    // Static children define the collection independently of the items prop.
    // Disable hidden keys so keyboard navigation skips them as well.
    if (hasStaticChildren || !hiddenOptions.size) {
      return {
        collectionItems: items,
        hiddenOptions,
        disabledKeys: [...getDisabledOptions(items), ...hiddenOptions],
      };
    }

    // With a render function, omit hidden items before React Stately builds nodes.
    const visible: T[] = [];
    for (const item of items) {
      if ('options' in item) {
        const options = item.options.filter(option => !hiddenOptions.has(option.key));
        if (options.length) {
          visible.push({...item, options});
        }
      } else if (!hiddenOptions.has(item.key)) {
        visible.push(item);
      }
    }
    return {
      collectionItems: visible,
      hiddenOptions,
      disabledKeys: getDisabledOptions(visible),
    };
  }, [filterValue, hasStaticChildren, items, maxOptions, shouldFilterResults]);
}

function OverlayContent<T extends SelectOptionOrSectionWithKey<string>>({
  askSeerButtonRef,
  customMenu,
  filterValue,
  hiddenOptions,
  isOpen,
  isLoading,
  listBoxProps,
  listBoxRef,
  onTabForward,
  popoverRef,
  state,
  overlayProps: positionedOverlayProps,
  portalTarget,
  totalOptions,
}: {
  askSeerButtonRef: React.RefObject<HTMLButtonElement | null>;
  filterValue: string;
  hiddenOptions: Set<SelectKey>;
  isOpen: boolean;
  listBoxProps: AriaListBoxOptions<any>;
  listBoxRef: React.RefObject<HTMLUListElement | null>;
  onTabForward: () => void;
  overlayProps: OverlayProps;
  popoverRef: React.RefObject<HTMLDivElement | null>;
  state: ComboBoxState<any>;
  totalOptions: number;
  customMenu?: CustomComboboxMenu<T>;
  isLoading?: boolean;
  portalTarget?: HTMLElement | null;
}) {
  const {enableAISearch} = useSearchQueryBuilderAI();
  const {menuPresentation} = useSearchQueryBuilderLayout();
  const overlayProps = withPanelOverlayProps(positionedOverlayProps, menuPresentation);
  const anyItemsShowing = totalOptions > hiddenOptions.size;

  if (!isOpen) {
    return <StyledPositionWrapper {...overlayProps} visible={false} />;
  }

  if (customMenu) {
    // oxlint-disable-next-line react/refs
    return customMenu({
      popoverRef,
      listBoxRef,
      isOpen,
      hiddenOptions,
      listBoxProps,
      onTabForward,
      state,
      overlayProps,
      filterValue,
      portalTarget,
      askSeerButtonRef,
    });
  }

  const listBox = (
    <StyledPositionWrapper {...overlayProps} visible={isOpen}>
      <ListBoxOverlay ref={popoverRef}>
        {isLoading && !anyItemsShowing ? (
          <Flex justify="center" align="center" height="140px" width="200px">
            <LoadingIndicator size={24} style={{margin: 0}} />
          </Flex>
        ) : (
          <Container flex="1 1 auto" minHeight="0" overflowY="auto">
            <ListBox
              {...listBoxProps}
              ref={listBoxRef}
              listState={state}
              hasSearch={!!filterValue}
              hiddenOptions={hiddenOptions}
              overlayIsOpen={isOpen}
              size="sm"
            />
          </Container>
        )}
        {isLoading && anyItemsShowing ? (
          <Flex justify="center" align="center" height="32px" width="100%">
            <LoadingIndicator size={24} style={{margin: 0}} />
          </Flex>
        ) : null}
        {enableAISearch ? (
          <Flex padding="sm" borderTopColor="secondary">
            <OpenAskSeerButton ref={askSeerButtonRef} onTabForward={onTabForward} />
          </Flex>
        ) : null}
      </ListBoxOverlay>
    </StyledPositionWrapper>
  );

  return portalTarget ? createPortal(listBox, portalTarget) : listBox;
}

/**
 * A combobox component which is used in freeText tokens and filter values.
 */
export function SearchQueryBuilderCombobox<
  T extends SelectOptionOrSectionWithKey<string>,
>({
  children,
  description,
  items,
  token,
  inputValue,
  filterValue = inputValue,
  placeholder,
  onCustomValueBlurred,
  onCustomValueCommitted,
  onOptionSelected,
  inputLabel,
  onExit,
  onKeyDown,
  onKeyDownCapture,
  onKeyUp,
  onInputChange,
  onOpenChange,
  onSearchQueryClear,
  autoFocus,
  openOnFocus,
  onFocus,
  tabIndex = -1,
  maxOptions,
  shouldFilterResults = true,
  shouldCloseOnInteractOutside,
  onPaste,
  onClick,
  customMenu,
  isLoading: incomingIsLoading,
  isOpen: incomingIsOpen,
  keepMenuOpenOnSelect,
  keepVisibleRef,
  'data-test-id': dataTestId,
  ref,
  renderInputValue,
}: SearchQueryBuilderComboboxProps<T>) {
  const {clearSearchQuery, dispatch} = useSearchQueryBuilderState();
  const {disabled} = useSearchQueryBuilderConfig();
  const {menuPresentation, panelRef, portalTarget, wrapperRef} =
    useSearchQueryBuilderLayout();
  const listBoxRef = useRef<HTMLUListElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const askSeerButtonRef = useRef<HTMLButtonElement>(null);
  const preventOverflowOptions = useMemo(() => ({boundary: document.body}), []);

  const {collectionItems, hiddenOptions, disabledKeys} = useComboboxItems({
    hasStaticChildren: defined(children) && typeof children !== 'function',
    items,
    filterValue,
    maxOptions,
    shouldFilterResults,
  });

  const openMenuRef = useRef<(() => void) | null>(null);

  const onValueChange = useCallback(
    (key: Key | null) => {
      if (!key) {
        return;
      }

      const selectedOption = findItemInSections(items, key);
      if (selectedOption) {
        onOptionSelected(selectedOption);
        if (keepMenuOpenOnSelect?.(selectedOption)) {
          openMenuRef.current?.();
        }
      }
    },
    [items, keepMenuOpenOnSelect, onOptionSelected]
  );

  const comboBoxProps: Partial<AriaComboBoxProps<T>> = {
    items: collectionItems,
    autoFocus,
    inputValue: filterValue,
    value: null,
    onChange: onValueChange,
    allowsCustomValue: true,
    disabledKeys,
    isDisabled: disabled,
  };

  const state = useComboBoxState<T>({
    children,
    allowsEmptyCollection: true,
    // We handle closing on blur ourselves to prevent the combobox from closing
    // when the user clicks inside the custom menu
    shouldCloseOnBlur: false,
    // We handle opening and closing ourselves to prevent the combobox from opening unexpectedly
    menuTrigger: 'manual',
    ...comboBoxProps,
  });
  // oxlint-disable-next-line react/refs
  openMenuRef.current = () => state.open();

  const {inputProps, listBoxProps} = useSearchTokenCombobox<T>(
    {
      ...comboBoxProps,
      'aria-label': inputLabel,
      listBoxRef,
      inputRef,
      popoverRef,
      tabTargetRef: askSeerButtonRef,
      // This component supplies a custom ariaHideOutside allowlist below.
      shouldHideOutside: false,
      shouldFocusWrap: true,
      onFocus: e => {
        if (openOnFocus || menuPresentation === 'panel') {
          state.open();
        }
        onFocus?.(e);
      },
      onBlur: e => {
        if (
          e.relatedTarget &&
          (getPopoverRoot(popoverRef.current)?.contains(e.relatedTarget) ||
            !shouldCloseOnInteractOutside?.(e.relatedTarget))
        ) {
          return;
        }
        onCustomValueBlurred(inputValue, e);
        state.close();
      },
      onKeyDown: e => {
        // React Aria's selectable collection stops key events from bubbling out of
        // an open combobox. Let the global command palette shortcut through.
        if (
          COMMAND_PALETTE_HOTKEYS.some(hotkey =>
            matchesKeyboardEvent(e.nativeEvent, hotkey)
          )
        ) {
          e.continuePropagation();
          return;
        }

        onKeyDown?.(e, {state});

        if (e.key === 'Escape') {
          state.close();
          onExit?.();
          return;
        }

        if (e.key === 'Enter') {
          if (isOpen && state.selectionManager.focusedKey) {
            return;
          }
          state.close();
          onCustomValueCommitted(inputValue);
          return;
        }

        if (
          e.key === 'ArrowDown' ||
          e.key === 'ArrowUp' ||
          /^\w$/.test(e.key) ||
          e.key === ','
        ) {
          if (isOpen || isCtrlKeyPressed(e)) {
            return;
          }
          state.open();
          return;
        }
      },
      onKeyUp,
    },
    state
  );

  // Reset the focused key when the user types in the input.
  // This is intentionally done in the onChange handler (not an effect watching
  // inputValue) so that programmatic inputValue changes (e.g. multi-select
  // checkbox toggles) don't reset focus and scroll position.
  const handleInputChange: React.ChangeEventHandler<HTMLInputElement> = useCallback(
    e => {
      onInputChange?.(e);
      state.selectionManager.setFocusedKey(null);
    },
    [onInputChange, state.selectionManager]
  );

  const totalOptions = items.reduce(
    (acc, item) => acc + (itemIsSection(item) ? item.options.length : 1),
    0
  );

  const hasCustomMenu = defined(customMenu);

  const isOpen = menuIsOpen({
    state,
    hiddenOptions,
    totalOptions,
    hasCustomMenu,
    isLoading: incomingIsLoading,
    isOpen: incomingIsOpen,
  });

  useEffect(() => {
    onOpenChange?.(isOpen);
  }, [onOpenChange, isOpen]);

  const {overlayProps, triggerProps} = useOverlay({
    type: 'listbox',
    isOpen,
    position: 'bottom-start',
    offset: MENU_OFFSET,
    isKeyboardDismissDisabled: true,
    shouldCloseOnBlur: true,
    shouldCloseOnInteractOutside: el => {
      if (
        popoverRef.current?.contains(el) ||
        wrapperRef.current?.contains(el) ||
        (menuPresentation === 'panel' &&
          isQueryBuilderPanelChrome(el, panelRef.current, portalTarget))
      ) {
        return false;
      }

      return shouldCloseOnInteractOutside?.(el) ?? true;
    },
    onInteractOutside: () => {
      if (state.inputValue) {
        onCustomValueBlurred(inputValue);
      } else {
        onExit?.();
      }
      state.close();
    },
    shouldApplyMinWidth: false,
    preventOverflowOptions,
    flipOptions: MENU_FLIP_OPTIONS,
  });

  const {
    refs: {
      floating: descriptionRef,
      setFloating: setDescriptionElement,
      setReference: setDescriptionReference,
    },
    floatingStyles: descriptionStyles,
  } = useFloating<HTMLInputElement>({
    placement: 'top-start',
    strategy: 'fixed',
    middleware: DESCRIPTION_MIDDLEWARE,
    whileElementsMounted: autoUpdate,
  });

  const handleInputClick: MouseEventHandler<HTMLInputElement> = useCallback(
    e => {
      e.stopPropagation();
      inputProps.onClick?.(e);
      if (menuPresentation === 'panel') {
        state.open();
      } else {
        state.toggle();
      }
      onClick?.(e);
    },
    [inputProps, menuPresentation, state, onClick]
  );

  // useCombobox will hide outside elements with aria-hidden="true" when it is open [1].
  // Because we switch elements when a custom menu is displayed, we need to manually
  // call this function an extra time to ensure the correct elements are hidden.
  //
  // [1]: https://github.com/adobe/react-spectrum/blob/main/packages/%40react-aria/combobox/src/useComboBox.ts#L337C3-L341C44
  useEffect(() => {
    if (isOpen) {
      return ariaHideOutside(
        [
          inputRef.current,
          getPopoverRoot(popoverRef.current),
          descriptionRef.current,
          keepVisibleRef?.current,
        ].filter(defined)
      );
    }

    return () => {};
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [inputRef, popoverRef, descriptionRef, isOpen, customMenu, keepVisibleRef]);

  const autosizeInput = useAutosizeInput({value: inputValue, placeholder});

  const InputComponent = renderInputValue ? HighlightedInput : UnstyledInput;
  const input = (
    <InputComponent
      {...inputProps}
      size="md"
      ref={mergeRefs(
        ref,
        inputRef,
        autosizeInput,
        triggerProps.ref as React.Ref<HTMLInputElement>,
        setDescriptionReference
      )}
      type="text"
      placeholder={placeholder}
      onClick={handleInputClick}
      value={inputValue}
      onChange={handleInputChange}
      tabIndex={tabIndex}
      onPaste={onPaste}
      disabled={disabled}
      onKeyDownCapture={e => {
        if (
          e.key === 'ArrowRight' &&
          isOpen &&
          e.currentTarget.selectionStart === inputValue.length &&
          e.currentTarget.selectionEnd === inputValue.length
        ) {
          const activeId = e.currentTarget.getAttribute('aria-activedescendant');
          if (activeId && focusMenuItemDetails(document.getElementById(activeId))) {
            e.preventDefault();
            e.stopPropagation();
            return;
          }
        }

        if (isCtrlKeyPressed(e) && (e.key === 'Backspace' || e.key === 'Delete')) {
          if (token.type === Token.FREE_TEXT) {
            e.preventDefault();
            e.stopPropagation();
            state.close();
            dispatch({
              type: 'DELETE_TO_CURSOR',
              token,
              cursorPosition: e.currentTarget.selectionStart ?? 0,
              inputValue,
              direction: e.key === 'Backspace' ? 'before' : 'after',
            });
            return;
          }

          if (!inputValue) {
            e.preventDefault();
            e.stopPropagation();
            onSearchQueryClear?.();
            state.close();
            clearSearchQuery({reopenDropdown: true});
            return;
          }
        }

        onKeyDownCapture?.(e, {state});
      }}
      data-test-id={dataTestId}
    />
  );

  return (
    <Flex align="stretch" width="100%" height="100%" position="relative">
      {renderInputValue ? (
        <HighlightStack>
          {input}
          <HighlightedValue aria-hidden>{renderInputValue(inputValue)}</HighlightedValue>
        </HighlightStack>
      ) : (
        input
      )}
      {description ? (
        <StyledPositionWrapper
          ref={setDescriptionElement}
          style={descriptionStyles}
          visible
          role="tooltip"
        >
          <DescriptionOverlay>{description}</DescriptionOverlay>
        </StyledPositionWrapper>
      ) : null}
      <OverlayContent
        askSeerButtonRef={askSeerButtonRef}
        customMenu={customMenu}
        filterValue={filterValue}
        hiddenOptions={hiddenOptions}
        isOpen={isOpen}
        isLoading={incomingIsLoading}
        listBoxProps={listBoxProps}
        listBoxRef={listBoxRef}
        onTabForward={() => {
          state.close();
          state.setFocused(false);
          onOpenChange?.(false);
        }}
        popoverRef={popoverRef}
        state={state}
        overlayProps={overlayProps}
        portalTarget={portalTarget}
        totalOptions={totalOptions}
      />
    </Flex>
  );
}

const UnstyledInput = styled(Input)`
  background: transparent;
  border: none;
  box-shadow: none;
  flex-grow: 1;
  padding: 0;
  height: auto;
  min-height: auto;
  resize: none;
  min-width: 1px;
  border-radius: 0;

  &:focus {
    outline: none;
    border: none;
    box-shadow: none;
  }
`;

// The input and its highlighted value share one grid cell at least as wide as the value's
// text, so the input never scrolls its own text out from under the highlighting.
const HighlightStack = styled('div')`
  display: grid;
  grid-template-columns: minmax(max-content, 1fr);
  flex-grow: 1;
`;

// WebKit doesn't kern across the highlighted value's token spans, so neither side kerns.
const HighlightedInput = styled(UnstyledInput)`
  grid-area: 1 / 1;
  min-width: 100%;
  color: transparent;
  caret-color: ${p => p.theme.tokens.content.primary};
  font-kerning: none;
  font-variant-ligatures: none;
`;

const HighlightedValue = styled('div')`
  grid-area: 1 / 1;
  align-self: center;
  padding-right: ${p => p.theme.space['2xs']};
  white-space: pre;
  pointer-events: none;
  font-family: ${p => p.theme.font.family.sans};
  font-weight: ${p => p.theme.font.weight.sans.regular};
  font-size: ${p => p.theme.form.md.fontSize};
  font-kerning: none;
  font-variant-ligatures: none;
`;

function getPopoverRoot(popover: HTMLElement | null) {
  return popover?.closest('[data-overlay-root]') ?? popover;
}

const StyledPositionWrapper = styled('div')<{visible?: boolean}>`
  display: ${p => (p.visible ? 'block' : 'none')};
  z-index: ${p => p.theme.zIndex.tooltip};
`;

const ListBoxOverlay = styled(Overlay)`
  max-height: 400px;
  min-width: 200px;
  width: 600px;
  max-width: fit-content;
  display: flex;
  flex-direction: column;
  overflow: hidden;
`;

const DescriptionOverlay = styled(Overlay)`
  min-width: 200px;
  max-width: 400px;
  padding: ${p => p.theme.space.md} ${p => p.theme.space.lg};
  line-height: ${p => p.theme.font.lineHeight.default};
`;
