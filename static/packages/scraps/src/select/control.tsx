import type * as React from 'react';
import {Fragment} from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';

import {Flex} from '@sentry/scraps/layout';
import {useTranslation} from '@sentry/scraps/translation';

import {SelectChips} from './chips';
import {SelectIndicators} from './indicators';
import type {SelectProps} from './props';
import type {SelectStyles} from './styles';
import {applyStyleSlot} from './types';
import type {SelectValue} from './types';
import {optionText, type SelectState} from './useSelectState';
import {isRenderable} from './utils';

/** The control box, the selected values, and the trigger input, followed by `children`. */
export function SelectControl<TValue, TOption extends SelectValue<TValue>>({
  children,
  containerRef,
  controlRef,
  inputProps,
  onContainerKeyDown,
  onControlClick,
  query,
  select,
  selectProps: props,
  selectStyles,
}: {
  children: React.ReactNode;
  /** Attributes that depend on the trigger type, such as role, value, and events. */
  inputProps: React.InputHTMLAttributes<HTMLInputElement>;
  /** Runs after a click on the control moves focus to the input. */
  onControlClick: (event: React.MouseEvent<HTMLDivElement>) => void;
  /** The search text in the trigger input. The value and placeholder hide while it is set. */
  query: string;
  select: SelectState<TValue, TOption>;
  selectProps: SelectProps<TValue, TOption>;
  selectStyles: SelectStyles;
  containerRef?: React.Ref<HTMLDivElement>;
  controlRef?: React.Ref<HTMLDivElement>;
  onContainerKeyDown?: React.KeyboardEventHandler<HTMLDivElement>;
}) {
  const {t} = useTranslation();
  const {disabled, name, styles} = props;
  const {clearable, focusedChip, inputRef, multiple, selected} = select;
  const {Value, MultiValueLabel} = props.components ?? {};
  const optionStyle = (option: SelectValue<TValue | string>) => ({
    data: option,
    isDisabled: Boolean(disabled || option.disabled),
    isSelected: true,
  });
  const showClearButton = clearable && selected.length > 0 && !disabled;
  const showQuery = query !== '';
  const first = selected[0];
  const activeChip = focusedChip === null ? undefined : selected[focusedChip];

  return (
    <div
      className={props.className}
      ref={containerRef}
      data-scraps-select=""
      onKeyDown={onContainerKeyDown}
      css={applyStyleSlot(styles, 'container', selectStyles.container, {
        isDisabled: disabled,
      })}
    >
      <div
        ref={controlRef}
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
          onControlClick(event);
        }}
      >
        {isRenderable(props.leadingItems) && (
          <Flex align="center" flexShrink={0} gap="xs" css={selectStyles.leadingItems}>
            {props.leadingItems}
          </Flex>
        )}
        <div css={selectStyles.values}>
          {multiple && (
            <SelectChips
              disabled={disabled}
              focusedChip={focusedChip}
              MultiValueLabel={MultiValueLabel}
              onRemove={select.remove}
              selectedRows={select.selectedRows}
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
              {props.placeholder === undefined ? t('Select...') : props.placeholder}
            </div>
          )}
          {selected.length > 0 && (
            <VisuallyHidden id={select.valueId}>
              {t('Selected: %s', selected.map(optionText).join(', '))}
            </VisuallyHidden>
          )}
          <input
            {...inputProps}
            id={props.id ?? select.inputId}
            aria-label={select.inputLabel}
            aria-labelledby={props['aria-labelledby']}
            aria-describedby={
              [props['aria-describedby'], selected.length ? select.valueId : undefined]
                .filter(Boolean)
                .join(' ') || undefined
            }
            autoComplete="off"
            autoFocus={props.autoFocus}
            disabled={disabled}
            ref={inputRef}
            aria-invalid={props['aria-invalid']}
            aria-expanded={select.isOpen}
            tabIndex={props.tabIndex}
            css={applyStyleSlot(styles, 'input', selectStyles.input, {})}
          />
        </div>
        <SelectIndicators
          dropdownIndicator={props.dropdownIndicator}
          isLoading={props.isLoading}
          isOpen={select.isOpen}
          onClear={select.clear}
          selectStyles={selectStyles}
          showClearButton={showClearButton}
          trailingItems={props.trailingItems}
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
      {children}
    </div>
  );
}
