import type * as React from 'react';
import {
  useCallback,
  useEffect,
  useId,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from 'react';
import {getItemId, useListBox} from '@react-aria/listbox';
import {ListKeyboardDelegate} from '@react-aria/selection';
import {scrollIntoView} from '@react-aria/utils';
import {Item, Section} from '@react-stately/collections';
import {useListState} from '@react-stately/list';
import type {OverlayTriggerState} from '@react-stately/overlays';
import type {Key} from '@react-types/shared';

import {useTranslation} from '@sentry/scraps/translation';
import {
  DEFAULT_VIRTUALIZE_THRESHOLD,
  flattenSections,
  getWidestMenuItemKey,
  useVirtualCollection,
} from '@sentry/scraps/useVirtualCollection';

import {createFilter} from './filter';
import {CREATE_KEY, useOptionIndex, type OptionRow} from './options';
import type {SelectProps} from './props';
import type {SelectValue} from './types';

const defaultFilter = createFilter();

export function optionText(option: SelectValue<unknown>) {
  return (
    option.textValue ??
    (typeof option.label === 'string' || typeof option.label === 'number'
      ? String(option.label)
      : String(option.value))
  );
}

type UpdateQuery = (value: string, reason: 'input' | 'reset') => void;

/** Kept apart from useSelectState so the open state can reset the query. */
export function useSelectQuery({
  inputValue,
  onInputChange,
}: {
  inputValue?: string;
  onInputChange?: UpdateQuery;
}) {
  const [localQuery, setLocalQuery] = useState('');
  const updateQuery: UpdateQuery = (value, reason) => {
    setLocalQuery(value);
    onInputChange?.(value, reason);
  };
  return {query: inputValue ?? localQuery, updateQuery};
}

type SelectStateOptions = {
  inputRef: React.RefObject<HTMLInputElement | null>;
  overlayState: OverlayTriggerState;
  query: string;
  updateQuery: UpdateQuery;
  afterChoose?: (fromKeyboard: boolean) => void;
  /** Keep the widest option mounted so the menu can measure and lock its width. */
  lockMenuWidth?: boolean;
};

/** Options, selection, and list state that the popover and the sheet share. */
export function useSelectState<TValue, TOption extends SelectValue<TValue>>(
  props: SelectProps<TValue, TOption>,
  {
    afterChoose,
    inputRef,
    lockMenuWidth = false,
    overlayState,
    query,
    updateQuery,
  }: SelectStateOptions
) {
  const {
    options,
    ref: selectHandleRef,
    isLoading,
    isValueEqual,
    multiple = false,
    clearable = multiple,
    creatable,
    size = 'md',
    virtualizeThreshold = DEFAULT_VIRTUALIZE_THRESHOLD,
  } = props;
  const {t} = useTranslation();
  const {isOpen} = overlayState;
  const listRef = useRef<HTMLUListElement>(null);
  const [focusedChip, setFocusedChip] = useState<number | null>(null);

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
    afterChoose?.(fromKeyboard);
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
  const inputId = useId();
  const valueId = useId();
  const widestKey =
    lockMenuWidth && isOpen && virtualized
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

  useImperativeHandle(
    selectHandleRef,
    () => ({
      focus: () => inputRef.current?.focus(),
      blur: () => {
        // Blur first so onBlur still sees the typed text. The sheet trigger has
        // no focus while the sheet is open, so only closing dismisses it.
        inputRef.current?.blur();
        overlayState.close();
      },
    }),
    [inputRef, overlayState]
  );

  const selectedOptionKey = selectedKeys.find(
    key => state.collection.getItem(key) && !selectionManager.isDisabled(key)
  );

  function changeQuery(value: string) {
    updateQuery(value, 'input');
    selectionManager.setFocusedKey(null);
    setFocusedChip(null);
    overlayState.open();
  }

  /** Chip navigation and removal from the trigger input. */
  function handleValueKey(event: React.KeyboardEvent<HTMLInputElement>) {
    if (!selected.length) {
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

  const inputLabel =
    props['aria-label'] ??
    (props.id || props['aria-labelledby'] ? undefined : t('Select options'));

  return {
    changeQuery,
    choose,
    clear,
    clearable,
    delegate,
    focusedChip,
    handleValueKey,
    inputId,
    inputLabel,
    inputRef,
    isOpen,
    listId,
    listRef,
    multiple,
    query,
    remove,
    rowsByKey,
    selected,
    selectedOptionKey,
    selectedRows,
    setFocusedChip,
    size,
    state,
    valueId,
    virtual,
    virtualized,
    widestKey,
  };
}

export type SelectState<TValue, TOption extends SelectValue<TValue>> = ReturnType<
  typeof useSelectState<TValue, TOption>
>;

/**
 * Connects the option list and scrolls to the selected option when the list mounts.
 *
 * Call it after any other useSelectableCollection for the same state. Options carry
 * the id of the last collection hook that rendered, and the list box looks up its
 * options by that id when it scrolls.
 */
export function useSelectListBox<TValue, TOption extends SelectValue<TValue>>(
  select: SelectState<TValue, TOption>,
  {
    virtualFocus,
    isMenuPositioned = true,
  }: {
    /**
     * True: focus stays in the input and the options are marked with aria-activedescendant.
     * False: options receive real focus and the list handles the keyboard.
     */
    virtualFocus: boolean;
    /** Scrolling to the selected option waits until this is true. */
    isMenuPositioned?: boolean;
  }
) {
  const {t} = useTranslation();
  const {delegate, isOpen, listRef, query, selectedOptionKey, state, virtual} = select;
  const {selectionManager} = state;
  const [listElement, setListElement] = useState<HTMLUListElement | null>(null);
  const scrolledLists = useRef<WeakSet<HTMLUListElement> | null>(null);

  // React Aria subscribes to scroll events when the ref object changes.
  // The list can mount later than Select, when its overlay opens.
  const listBoxRef = useMemo(() => ({current: listElement}), [listElement]);
  const {listBoxProps} = useListBox(
    {
      id: select.listId,
      'aria-label': t('Options'),
      isVirtualized: select.virtualized,
      shouldSelectOnPressUp: true,
      ...(virtualFocus
        ? {shouldUseVirtualFocus: true, shouldFocusOnHover: true}
        : {
            keyboardDelegate: delegate,
            shouldFocusWrap: true,
            escapeKeyBehavior: 'none' as const,
            // Not in the listbox types, but React Aria forwards it to useSelectableCollection.
            disallowSelectAll: true,
          }),
    },
    state,
    listBoxRef
  );

  const focusedKey = selectionManager.focusedKey;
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
    [listRef, scrollKey, scrollToKey, selectedOptionId]
  );

  return {attachList, listBoxProps};
}

export type SelectListBoxState = ReturnType<typeof useSelectListBox>;
