import type * as React from 'react';
import {
  Fragment,
  useCallback,
  useEffect,
  useId,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from 'react';
import {type CSSObject, useTheme} from '@emotion/react';
import {useInteractOutside} from '@react-aria/interactions';
import {getItemId, useListBox} from '@react-aria/listbox';
import {ListKeyboardDelegate, useSelectableCollection} from '@react-aria/selection';
import {scrollIntoView, useObjectRef} from '@react-aria/utils';
import {VisuallyHidden} from '@react-aria/visually-hidden';
import {Item, Section} from '@react-stately/collections';
import {useListState} from '@react-stately/list';
import {useOverlayTriggerState} from '@react-stately/overlays';
import type {Key} from '@react-types/shared';

import {BottomSheet, type BottomSheetProps} from '@sentry/scraps/bottomSheet';
import {Flex} from '@sentry/scraps/layout';
import type {FormSize} from '@sentry/scraps/theme';
import {useTranslation} from '@sentry/scraps/translation';
import {useMedia} from '@sentry/scraps/useMedia';
import {useOverlay} from '@sentry/scraps/useOverlay';
import {
  DEFAULT_VIRTUALIZE_THRESHOLD,
  flattenSections,
  getWidestMenuItemKey,
  useVirtualCollection,
} from '@sentry/scraps/useVirtualCollection';

import {SelectChips} from './chips';
import {createFilter} from './filter';
import {SelectIndicators} from './indicators';
import {MENU_GAP, SelectMenu} from './menu';
import {CREATE_KEY, useOptionIndex, type OptionRow} from './options';
import {getSelectStyles} from './styles';
import {applyStyleSlot} from './types';
import type {
  SelectComponents,
  SelectHandle,
  SelectSelectionProps,
  SelectValue,
  StylesConfig,
} from './types';
import {isRenderable} from './utils';

export type BaseSelectProps<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
  TSelected extends SelectValue<TValue | string> = TOption,
> = {
  // Include TValue here so options infer the value type without a selected value.
  options: ReadonlyArray<
    | (TOption & SelectValue<TValue>)
    | {options: ReadonlyArray<TOption & SelectValue<TValue>>; label?: React.ReactNode}
  >;
  'aria-describedby'?: string;
  'aria-invalid'?: boolean;
  'aria-label'?: string;
  'aria-labelledby'?: string;
  autoFocus?: boolean;
  /** Blur after selection. Defaults to true for single selects, false for multiple. */
  blurInputOnSelect?: boolean;
  className?: string;
  /** Customize content while Select retains input, option, and chip behavior. */
  components?: Pick<SelectComponents<TOption>, 'OptionLabel'> &
    Omit<SelectComponents<TSelected>, 'OptionLabel'>;
  /** Allow values that are not in `options`. */
  creatable?: boolean;
  disabled?: boolean;
  /** Set to null to hide the dropdown indicator. */
  dropdownIndicator?: React.ReactNode;
  filterOption?: ((option: TOption, input: string) => boolean) | null;
  formatCreateLabel?: (input: string) => React.ReactNode;
  /** ID of the native input, for association with a label. */
  id?: string;
  /** Ref to the native search input. */
  inputRef?: React.Ref<HTMLInputElement>;
  inputValue?: string;
  isInsideModal?: boolean;
  isLoading?: boolean;
  /** Controlled menu state. */
  isOpen?: boolean;
  /** Compare object values. Values are compared with === by default. */
  isValueEqual?: (a: TValue, b: TValue) => boolean;
  /** Centered content inside the control, before the selected value and input. */
  leadingItems?: React.ReactNode;
  loadingMessage?: () => React.ReactNode;
  maxMenuHeight?: number;
  /** Maximum menu width in pixels, or '100%' to use the control width. */
  maxMenuWidth?: number | '100%';
  /** Align the menu with the start or end edge of the control. Defaults to start. */
  menuAlign?: 'start' | 'end';
  minMenuHeight?: number;
  name?: string;
  noOptionsMessage?: (state: {inputValue: string}) => React.ReactNode;
  /** Called when focus leaves the input or moves out of the open menu. */
  onBlur?: React.FocusEventHandler<HTMLInputElement | HTMLDivElement>;
  onCreateOption?: (input: string) => void;
  onFocus?: React.FocusEventHandler<HTMLInputElement>;
  /** Search text changes, including resets after selection, blur, or menu close. */
  onInputChange?: (input: string, reason: 'input' | 'reset') => void;
  onKeyDown?: React.KeyboardEventHandler<HTMLElement>;
  onOpenChange?: (isOpen: boolean) => void;
  openMenuOnClick?: boolean;
  placeholder?: React.ReactNode;
  ref?: React.Ref<SelectHandle>;
  showCreateOptionIcon?: boolean;
  showDividers?: boolean;
  size?: FormSize;
  styles?: StylesConfig<NoInfer<TValue | string>, NoInfer<TSelected>>;
  tabIndex?: number;
  /** Content beside the clear button and dropdown indicator. Each item is centered in a slot at least 24px wide. */
  trailingItems?: React.ReactNode;
  /** Virtualize when the number of options, including grouped options, exceeds this threshold. Defaults to 150. */
  virtualizeThreshold?: number;
} & (
  | {openMenuOnFocus?: never; searchable?: boolean}
  | {
      searchable: true;
      /** Open the menu when the search input gets focus. */
      openMenuOnFocus?: boolean;
    }
) &
  (
    | {
        /** Content after the options in an inline menu, outside the scroll container. */
        menuFooter?: React.ReactNode;
        menuPortalTarget?: null;
      }
    | {menuFooter?: never; menuPortalTarget?: HTMLElement | null}
  );

type DisabledSelectionProps<Props extends {onChange: unknown}> = Props extends unknown
  ? Omit<Props, 'onChange'> & {disabled: true; onChange?: Props['onChange']}
  : never;

type SelectionProps<TValue, TOption> =
  | SelectSelectionProps<TValue, TOption>
  | DisabledSelectionProps<SelectSelectionProps<TValue, TOption>>;

type ResolvedOption<TValue, TOption> = TOption | SelectValue<TValue | string>;

export type ControlProps<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
> = BaseSelectProps<TValue, TOption> &
  SelectionProps<TValue, TOption> & {creatable?: false};

export type CreatableControlProps<
  TValue,
  TOption extends SelectValue<TValue> = SelectValue<TValue>,
> = BaseSelectProps<TValue, TOption, ResolvedOption<TValue, TOption>> &
  SelectionProps<TValue, ResolvedOption<TValue, TOption>> & {
    creatable: boolean | undefined;
  };

const defaultFilter = createFilter();

function optionText(option: SelectValue<unknown>) {
  return (
    option.textValue ??
    (typeof option.label === 'string' || typeof option.label === 'number'
      ? String(option.label)
      : String(option.value))
  );
}

export function Select<TValue, TOption extends SelectValue<TValue> = SelectValue<TValue>>(
  props: ControlProps<TValue, TOption>
): React.JSX.Element;
export function Select<TValue, TOption extends SelectValue<TValue> = SelectValue<TValue>>(
  props: CreatableControlProps<TValue, TOption>
): React.JSX.Element;
export function Select<TValue, TOption extends SelectValue<TValue> = SelectValue<TValue>>(
  props: ControlProps<TValue, TOption> | CreatableControlProps<TValue, TOption>
): React.JSX.Element;
export function Select<TValue, TOption extends SelectValue<TValue>>(
  props: BaseSelectProps<TValue, TOption, ResolvedOption<TValue, TOption>> &
    SelectionProps<TValue, ResolvedOption<TValue, TOption>>
) {
  const coarsePointer = useMedia('(pointer: coarse)');
  return (
    <SelectControl<TValue, TOption>
      {...props}
      Sheet={coarsePointer ? BottomSheet : undefined}
    />
  );
}

export function SelectControl<TValue, TOption extends SelectValue<TValue>>(
  props: BaseSelectProps<TValue, TOption, ResolvedOption<TValue, TOption>> &
    SelectionProps<TValue, ResolvedOption<TValue, TOption>> & {
      Sheet?: React.ComponentType<BottomSheetProps>;
    }
) {
  const {
    options,
    ref: selectHandleRef,
    inputRef: providedInputRef,
    isLoading,
    dropdownIndicator,
    leadingItems,
    trailingItems,
    placeholder,
    isValueEqual,
    multiple = false,
    clearable = multiple,
    disabled,
    creatable,
    searchable = true,
    styles,
    size = 'md',
    menuAlign = 'start',
    virtualizeThreshold = DEFAULT_VIRTUALIZE_THRESHOLD,
    components,
    blurInputOnSelect = !multiple,
    inputValue,
    maxMenuHeight = 300,
    minMenuHeight,
    openMenuOnClick = true,
    openMenuOnFocus = false,
    menuPortalTarget,
    name,
    Sheet,
  } = props;
  const controlSearchable = searchable && !Sheet;
  const {t} = useTranslation();
  const theme = useTheme();
  const inputRef = useObjectRef(providedInputRef);
  const inactiveInputRef = useRef<HTMLInputElement>(null);
  const blurFrame = useRef<number | null>(null);
  const restoreTriggerFocus = useRef(false);
  const selectRef = useRef<HTMLDivElement>(null);
  const controlRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const [listElement, setListElement] = useState<HTMLUListElement | null>(null);
  const scrolledLists = useRef<WeakSet<HTMLUListElement> | null>(null);
  const [localQuery, setLocalQuery] = useState('');
  const [focused, setFocused] = useState(false);
  const [focusedChip, setFocusedChip] = useState<number | null>(null);
  const query = inputValue ?? localQuery;

  const cancelSelectionBlur = useCallback(() => {
    if (blurFrame.current !== null) {
      cancelAnimationFrame(blurFrame.current);
      blurFrame.current = null;
    }
  }, []);

  useEffect(() => cancelSelectionBlur, [cancelSelectionBlur]);

  function updateQuery(value: string, reason: 'input' | 'reset') {
    setLocalQuery(value);
    props.onInputChange?.(value, reason);
  }

  const overlayState = useOverlayTriggerState({
    isOpen: disabled ? false : props.isOpen,
    onOpenChange: open => {
      if (open) {
        cancelSelectionBlur();
      } else {
        updateQuery('', 'reset');
      }
      props.onOpenChange?.(open);
    },
  });
  const {isOpen} = overlayState;
  const {
    isPositioned: isOverlayPositioned,
    overlayRef,
    overlayProps: {ref: setOverlayElement, style: overlayStyle},
    triggerProps: {ref: setTriggerElement},
  } = useOverlay({
    isOpen: !Sheet && isOpen,
    onOpenChange: overlayState.setOpen,
    position: `bottom-${menuAlign}`,
    offset: MENU_GAP,
    strategy: menuPortalTarget ? 'fixed' : 'absolute',
    type: 'listbox',
    isKeyboardDismissDisabled: true,
    isDismissable: false,
  });
  const setControlElement = useCallback(
    (element: HTMLDivElement | null) => {
      controlRef.current = element;
      if (!Sheet) {
        setTriggerElement(element);
      }
    },
    [Sheet, setTriggerElement]
  );
  useInteractOutside({
    ref: selectRef,
    isDisabled: !!Sheet || !isOpen,
    onInteractOutside: event => {
      if (event.target instanceof Node && !overlayRef.current?.contains(event.target)) {
        overlayState.close();
      }
    },
  });

  const {entries, rows, selectedRows, canCreate} = useOptionIndex(options, {
    creatable,
    isLoading,
    isValueEqual,
    query,
    values: props.multiple ? props.value : [props.value],
  });
  const virtualized = rows.length > virtualizeThreshold;
  const rowsByKey = new Map<Key, TOption>(rows.map(row => [row.key, row.option]));
  const selectedKeys = selectedRows.flatMap(({key}) => (key === undefined ? [] : [key]));
  const selected = selectedRows.map(({option}) => option);
  const disabledKeys = rows.flatMap(({key, option}) => (option.disabled ? [key] : []));

  function choose(
    key: Key,
    {deselect = false, fromKeyboard = false}: {deselect?: boolean; fromKeyboard?: boolean}
  ) {
    const option = rowsByKey.get(key);
    if (key !== CREATE_KEY && (!option || option.disabled)) {
      return;
    }
    const created = key === CREATE_KEY;
    const choice = option ?? {value: query, label: query};
    setFocusedChip(null);
    if (!multiple && isOpen) {
      overlayState.close();
    } else {
      updateQuery('', 'reset');
    }
    if (created && props.onCreateOption) {
      props.onCreateOption(query);
    } else if (props.multiple) {
      props.onChange?.(
        deselect
          ? selectedRows.filter(row => row.key !== key).map(row => row.option)
          : [...selected, choice]
      );
    } else {
      props.onChange?.(choice);
    }
    if (blurInputOnSelect && !Sheet) {
      const input = inputRef.current;
      if (fromKeyboard) {
        input?.blur();
      } else {
        // React Aria keeps focus on the input until the pointer press finishes.
        blurFrame.current = requestAnimationFrame(() => {
          blurFrame.current = null;
          input?.blur();
        });
      }
    }
  }

  function clear() {
    if (props.multiple) {
      props.onChange?.([]);
    } else if (props.clearable) {
      props.onChange?.(null);
    }
    setFocusedChip(null);
    inputRef.current?.focus();
  }

  function remove(index: number) {
    if (!props.multiple) {
      return;
    }
    props.onChange?.(selected.filter((_, itemIndex) => itemIndex !== index));
    setFocusedChip(null);
    inputRef.current?.focus();
  }

  const matches = (row: OptionRow<TOption>) =>
    props.filterOption === null ||
    (props.filterOption ?? defaultFilter)(row.option, query);

  const collection = entries
    .map((entry, index) => {
      if (!('rows' in entry)) {
        return matches(entry) ? (
          <Item key={entry.key} textValue={optionText(entry.option)}>
            {entry.option.label}
          </Item>
        ) : null;
      }
      const children = entry.rows.filter(matches).map(({key, option}) => (
        <Item key={key} textValue={optionText(option)}>
          {option.label}
        </Item>
      ));
      return children.length > 0 ? (
        <Section key={`section:${index}`} title={entry.label}>
          {children}
        </Section>
      ) : null;
    })
    .filter(child => child !== null);
  if (canCreate) {
    collection.push(
      <Item key={CREATE_KEY} textValue={query}>
        {props.formatCreateLabel?.(query) ?? t('Create "%s"', query)}
      </Item>
    );
  }

  const state = useListState({
    children: collection,
    disabledKeys,
    selectedKeys,
    selectionMode: multiple ? 'multiple' : 'single',
    selectionBehavior: 'toggle',
    disallowEmptySelection: !multiple,
    allowDuplicateSelectionEvents: true,
    onSelectionChange: keys => {
      if (keys === 'all') {
        return;
      }
      const added = [...keys].find(key => !selectedKeys.includes(String(key)));
      const removed = selectedKeys.find(key => !keys.has(key));
      const key = added ?? removed ?? keys.values().next().value;
      if (key !== undefined) {
        choose(key, {deselect: added === undefined && removed !== undefined});
      }
    },
  });
  const {selectionManager} = state;
  const listId = useId();
  const sheetId = useId();
  const inputId = useId();
  const valueId = useId();
  const selectStyles = getSelectStyles(theme, size, {
    disabled,
    focused,
    hasChips: multiple && selected.length > 0,
    hasQuery: !Sheet && query !== '',
    searchable: controlSearchable,
  });
  const {maxMenuWidth} = props;
  const baseMenuStyle: CSSObject = {
    ...selectStyles.menu,
    maxWidth: maxMenuWidth === '100%' ? (overlayStyle?.minWidth ?? '100%') : maxMenuWidth,
  };
  const menuStyle = applyStyleSlot(styles, 'menu', baseMenuStyle, {});
  const shouldLockMenuWidth =
    !Sheet && isOpen && virtualized && menuStyle.width === 'max-content';
  const widestKey = shouldLockMenuWidth
    ? getWidestMenuItemKey(
        flattenSections(state.collection).filter(node => node.type === 'item')
      )
    : undefined;
  const virtual = useVirtualCollection({
    collection: state.collection,
    enabled: virtualized,
    scrollRef: listRef,
    focusedKey: isOpen ? selectionManager.focusedKey : null,
    listPadding: 4,
    size,
    widestKey,
  });
  const {collection: listCollection, disabledKeys: listDisabledKeys} = state;
  const delegate = useMemo(
    () =>
      new ListKeyboardDelegate({
        collection: listCollection,
        disabledKeys: listDisabledKeys,
        ref: listRef,
        layoutDelegate: virtual.layoutDelegate,
      }),
    [listCollection, listDisabledKeys, listRef, virtual.layoutDelegate]
  );
  const {collectionProps} = useSelectableCollection({
    selectionManager,
    keyboardDelegate: delegate,
    // The collection hook would otherwise intercept focus restoration to the sheet trigger.
    ref: Sheet ? inactiveInputRef : inputRef,
    shouldFocusWrap: true,
    shouldUseVirtualFocus: true,
    disallowTypeAhead: true,
    disallowSelectAll: true,
    disallowEmptySelection: true,
    isVirtualized: virtualized,
  });

  // React Aria subscribes to scroll events when the ref object changes.
  // The list can mount later than Select, when its overlay opens.
  const listBoxRef = useMemo(() => ({current: listElement}), [listElement]);
  const {listBoxProps} = useListBox(
    {
      id: listId,
      'aria-label': t('Options'),
      shouldUseVirtualFocus: !Sheet,
      shouldFocusOnHover: !Sheet,
      shouldSelectOnPressUp: true,
      isVirtualized: virtualized,
      ...(Sheet && {
        keyboardDelegate: delegate,
        shouldFocusWrap: true,
        escapeKeyBehavior: 'none',
        disallowSelectAll: true,
      }),
    },
    state,
    listBoxRef
  );

  useImperativeHandle(
    selectHandleRef,
    () => ({
      focus: () => inputRef.current?.focus(),
      blur: () => inputRef.current?.blur(),
    }),
    [inputRef]
  );

  const focusedKey = selectionManager.focusedKey;
  const selectedOptionKey = selectedKeys.find(
    key => state.collection.getItem(key) && !selectionManager.isDisabled(key)
  );
  useEffect(() => {
    if (!isOpen) {
      if (focusedKey != null) {
        selectionManager.setFocusedKey(null);
      }
      return;
    }
    if (focusedKey == null && state.collection.size > 0) {
      selectionManager.setFocusedKey(
        (query ? null : selectedOptionKey) ?? delegate.getFirstKey()
      );
    }
  }, [
    delegate,
    isOpen,
    focusedKey,
    query,
    selectedOptionKey,
    selectionManager,
    state.collection,
  ]);

  const isMenuPositioned =
    !!Sheet || menuStyle.position === 'initial' || isOverlayPositioned;
  const {scrollToKey} = virtual;
  const scrollKey =
    !isMenuPositioned || query || selectedOptionKey == null
      ? undefined
      : String(selectedOptionKey);
  const selectedOptionId =
    scrollKey === undefined ? undefined : getItemId(state, scrollKey);
  const attachList = useCallback(
    (list: HTMLUListElement | null) => {
      listRef.current = list;
      setListElement(list);
      if (!list || scrolledLists.current?.has(list) || scrollKey === undefined) {
        return;
      }

      const frame = requestAnimationFrame(() => {
        if (scrollToKey) {
          scrollToKey(scrollKey);
        } else {
          const option =
            selectedOptionId && list.ownerDocument.getElementById(selectedOptionId);
          if (!option) {
            return;
          }
          scrollIntoView(list, option);
        }
        (scrolledLists.current ??= new WeakSet()).add(list);
      });

      return () => {
        cancelAnimationFrame(frame);
        listRef.current = null;
        setListElement(null);
      };
    },
    [scrollKey, scrollToKey, selectedOptionId]
  );

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    props.onKeyDown?.(event);
    if (event.defaultPrevented || event.nativeEvent.isComposing) {
      return;
    }

    if (!handleMenuKey(event)) {
      handleValueKey(event);
    }
  }

  function handleMenuKey(event: React.KeyboardEvent<HTMLInputElement>): boolean {
    if (Sheet) {
      if (['Enter', ' ', 'ArrowDown', 'ArrowUp'].includes(event.key)) {
        event.preventDefault();
        overlayState.open();
        return true;
      }
      return false;
    }

    const isSpaceAction = event.key === ' ' && (!searchable || !query);
    if (isSpaceAction && !isOpen) {
      event.preventDefault();
      overlayState.open();
      return true;
    }
    if (isOpen && (event.key === 'Enter' || isSpaceAction)) {
      event.preventDefault();
      const key = focusedKey ?? delegate.getFirstKey();
      if (key != null) {
        choose(key, {
          deselect: multiple && selectionManager.isSelected(key),
          fromKeyboard: true,
        });
      }
      return true;
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (!isOpen || focusedKey == null) {
        const edgeKey =
          event.key === 'ArrowDown' ? delegate.getFirstKey() : delegate.getLastKey();
        selectionManager.setFocusedKey(isOpen ? edgeKey : (selectedOptionKey ?? edgeKey));
        overlayState.open();
      } else {
        collectionProps.onKeyDown?.(event);
      }
      return true;
    }
    if (
      isOpen &&
      focusedKey != null &&
      ['PageUp', 'PageDown', 'Home', 'End'].includes(event.key)
    ) {
      collectionProps.onKeyDown?.(event);
      return true;
    }
    return false;
  }

  function handleValueKey(event: React.KeyboardEvent<HTMLInputElement>) {
    if ((!Sheet && query) || !selected.length) {
      return;
    }
    if (multiple && event.key === 'ArrowLeft') {
      setFocusedChip(Math.max(0, (focusedChip ?? selected.length) - 1));
    } else if (multiple && event.key === 'ArrowRight') {
      setFocusedChip(
        focusedChip != null && focusedChip < selected.length - 1 ? focusedChip + 1 : null
      );
    } else if (
      focusedChip != null &&
      (event.key === 'Backspace' || event.key === 'Delete')
    ) {
      remove(focusedChip);
    } else if (event.key === 'Backspace' && clearable) {
      event.preventDefault();
      if (multiple) {
        remove(selected.length - 1);
      } else {
        clear();
      }
    }
  }

  function onSearchChange(event: React.ChangeEvent<HTMLInputElement>) {
    updateQuery(event.currentTarget.value, 'input');
    selectionManager.setFocusedKey(null);
    setFocusedChip(null);
    overlayState.open();
  }

  function onSheetSearchKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    props.onKeyDown?.(event);
    if (
      event.defaultPrevented ||
      event.nativeEvent.isComposing ||
      (event.key !== 'ArrowDown' && event.key !== 'Enter')
    ) {
      return;
    }
    event.preventDefault();
    const key = focusedKey ?? delegate.getFirstKey();
    if (key == null) {
      return;
    }
    if (event.key === 'ArrowDown') {
      selectionManager.setFocusedKey(key);
      listRef.current?.focus();
    } else {
      choose(key, {deselect: multiple && selectionManager.isSelected(key)});
    }
  }

  const inputEvents = {
    onChange: Sheet ? undefined : onSearchChange,
    onFocus: (event: React.FocusEvent<HTMLInputElement>) => {
      cancelSelectionBlur();
      setFocused(true);
      if (Sheet && restoreTriggerFocus.current) {
        restoreTriggerFocus.current = false;
        return;
      }
      if (!Sheet) {
        selectionManager.setFocused(true);
      }
      props.onFocus?.(event);
      if (openMenuOnFocus) {
        overlayState.open();
      }
    },
    onBlur: (event: React.FocusEvent<HTMLInputElement>) => {
      setFocused(false);
      setFocusedChip(null);
      if (Sheet && isOpen) {
        restoreTriggerFocus.current = true;
        return;
      }
      selectionManager.setFocused(false);
      if (overlayRef.current?.contains(event.relatedTarget)) {
        return;
      }
      props.onBlur?.(event);
      if (isOpen) {
        overlayState.close();
      } else {
        updateQuery('', 'reset');
      }
    },
  };
  const optionStyle = (option: SelectValue<TValue | string>) => ({
    data: option,
    isDisabled: Boolean(disabled || option.disabled),
    isSelected: true,
  });
  const {Value, MultiValueLabel, OptionLabel} = components ?? {};
  const showClearButton = clearable && selected.length > 0 && !disabled;
  const first = selected[0];
  const activeChip = focusedChip === null ? undefined : selected[focusedChip];
  const showQuery = !Sheet && query !== '';
  const triggerLabel =
    props['aria-label'] ??
    (props.id || props['aria-labelledby'] ? undefined : t('Select options'));
  const menu = isOpen && (
    <SelectMenu
      controlRef={controlRef}
      inSheet={!!Sheet}
      isInsideModal={props.isInsideModal}
      isLoading={isLoading}
      listBoxProps={listBoxProps}
      listRef={attachList}
      loadingMessage={props.loadingMessage}
      maxMenuHeight={maxMenuHeight}
      menuFooter={props.menuFooter}
      menuPortalTarget={menuPortalTarget}
      menuStyle={menuStyle}
      minMenuHeight={minMenuHeight}
      multiple={multiple}
      noOptionsMessage={props.noOptionsMessage}
      onBlurOutside={event => {
        props.onBlur?.(event);
        overlayState.close();
      }}
      OptionLabel={OptionLabel}
      overlayStyle={overlayStyle}
      query={query}
      rowsByKey={rowsByKey}
      searchProps={
        Sheet && searchable
          ? {
              'aria-controls': listId,
              onChange: onSearchChange,
              onKeyDown: onSheetSearchKeyDown,
              value: query,
            }
          : undefined
      }
      selectStyles={selectStyles}
      setOverlayElement={setOverlayElement}
      showCreateOptionIcon={props.showCreateOptionIcon}
      showDividers={props.showDividers}
      size={size}
      state={state}
      styles={styles}
      virtual={virtual}
      virtualized={virtualized}
      widestKey={widestKey}
    />
  );

  return (
    <div
      className={props.className}
      ref={selectRef}
      data-scraps-select=""
      onKeyDown={event => {
        if (Sheet || !isOpen || event.defaultPrevented || event.nativeEvent.isComposing) {
          return;
        }
        if (event.key !== 'Escape') {
          return;
        }

        const input = inputRef.current;
        const fromMenu =
          event.target instanceof Node && overlayRef.current?.contains(event.target);
        if (event.target !== input && !fromMenu) {
          return;
        }

        event.preventDefault();
        event.stopPropagation();
        if (fromMenu) {
          input?.focus();
        }
        overlayState.close();
      }}
      css={applyStyleSlot(styles, 'container', selectStyles.container, {
        isDisabled: disabled,
      })}
    >
      <div
        ref={setControlElement}
        css={applyStyleSlot(styles, 'control', selectStyles.control, {
          isDisabled: disabled,
        })}
        onMouseDown={event => {
          if (
            event.target !== inputRef.current &&
            !(event.target instanceof Element && event.target.closest('button'))
          ) {
            event.preventDefault();
          }
        }}
        onClick={event => {
          if (
            disabled ||
            (event.target instanceof Element && event.target.closest('button'))
          ) {
            return;
          }
          event.preventDefault();
          inputRef.current?.focus();
          if (Sheet) {
            if (openMenuOnClick) {
              overlayState.open();
            }
            return;
          }
          if (
            openMenuOnClick &&
            (!isOpen || event.target !== inputRef.current || !searchable)
          ) {
            overlayState.toggle();
          }
        }}
      >
        {isRenderable(leadingItems) && (
          <Flex align="center" flexShrink={0} gap="xs" css={selectStyles.leadingItems}>
            {leadingItems}
          </Flex>
        )}
        <div css={selectStyles.values}>
          {multiple && (
            <SelectChips
              disabled={disabled}
              focusedChip={focusedChip}
              MultiValueLabel={MultiValueLabel}
              onRemove={remove}
              selectedRows={selectedRows}
              selectStyles={selectStyles}
              styles={styles}
            />
          )}
          {!showQuery && !multiple && first && (
            <div
              css={applyStyleSlot(
                styles,
                'singleValue',
                selectStyles.singleValue,
                optionStyle(first)
              )}
            >
              {Value ? (
                <Value option={first} />
              ) : (
                <Fragment>
                  {typeof first.leadingItems === 'function'
                    ? first.leadingItems({
                        disabled: Boolean(disabled),
                        isSelected: true,
                        isFocused: false,
                      })
                    : first.leadingItems}
                  <span css={selectStyles.valueLabel}>{first.label}</span>
                </Fragment>
              )}
            </div>
          )}
          {!showQuery && !selected.length && (
            <div
              css={applyStyleSlot(styles, 'placeholder', selectStyles.placeholder, {})}
            >
              {placeholder === undefined ? t('Select...') : placeholder}
            </div>
          )}
          {selected.length > 0 && (
            <VisuallyHidden id={valueId}>
              {t('Selected: %s', selected.map(optionText).join(', '))}
            </VisuallyHidden>
          )}
          <input
            {...inputEvents}
            id={props.id ?? inputId}
            type={Sheet ? 'button' : 'text'}
            aria-label={triggerLabel}
            aria-labelledby={props['aria-labelledby']}
            aria-describedby={
              [props['aria-describedby'], selected.length ? valueId : undefined]
                .filter(Boolean)
                .join(' ') || undefined
            }
            value={Sheet ? '' : query}
            autoComplete="off"
            autoFocus={props.autoFocus}
            readOnly={!Sheet && !searchable}
            disabled={disabled}
            ref={inputRef}
            role={Sheet ? undefined : 'combobox'}
            onKeyDown={onKeyDown}
            onPointerDown={cancelSelectionBlur}
            aria-invalid={props['aria-invalid']}
            aria-autocomplete={Sheet ? undefined : searchable ? 'list' : 'none'}
            aria-haspopup={Sheet ? 'dialog' : undefined}
            aria-expanded={isOpen}
            aria-controls={isOpen ? (Sheet ? sheetId : listId) : undefined}
            aria-activedescendant={
              !Sheet &&
              isOpen &&
              focusedKey != null &&
              virtual.rows.some(row => row.node.key === focusedKey)
                ? getItemId(state, focusedKey)
                : undefined
            }
            tabIndex={props.tabIndex}
            css={applyStyleSlot(styles, 'input', selectStyles.input, {})}
          />
        </div>
        <SelectIndicators
          dropdownIndicator={dropdownIndicator}
          isLoading={isLoading}
          isOpen={isOpen}
          onClear={clear}
          selectStyles={selectStyles}
          showClearButton={showClearButton}
          trailingItems={trailingItems}
        />
      </div>
      {multiple && (
        <VisuallyHidden role="status" aria-atomic="true">
          {!showQuery && focusedChip !== null && activeChip
            ? t(
                '%s, %s of %s. Press Backspace to remove.',
                optionText(activeChip),
                focusedChip + 1,
                selected.length
              )
            : null}
        </VisuallyHidden>
      )}
      {name &&
        !disabled &&
        (selected.length ? selected : [null]).map((option, index) => (
          <input
            key={index}
            type="hidden"
            name={name}
            value={String(option?.value ?? '')}
          />
        ))}
      {Sheet ? (
        <Sheet
          id={sheetId}
          isOpen={isOpen}
          onOpenChange={overlayState.setOpen}
          scrollContent={false}
          {...(props['aria-labelledby']
            ? {'aria-labelledby': props['aria-labelledby']}
            : {'aria-label': triggerLabel ?? t('Select options')})}
        >
          {menu}
        </Sheet>
      ) : (
        menu
      )}
    </div>
  );
}
