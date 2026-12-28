import {useLayoutEffect, useRef} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {parseTime, Time} from '@internationalized/date';
import {FocusScope} from '@react-aria/focus';
import {useDateFormatter} from '@react-aria/i18n';
import {useListBox, useOption} from '@react-aria/listbox';
import {Item} from '@react-stately/collections';
import {type ListState, useListState} from '@react-stately/list';
import type {Node} from '@react-types/shared';
import {IconClock} from '@sentry/icons/clock';

import {Button} from '@sentry/scraps/button';
import {useClock} from '@sentry/scraps/dateTime';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Overlay, PositionWrapper} from '@sentry/scraps/overlay';
import {useOverlay} from '@sentry/scraps/useOverlay';

import {t} from 'sentry/locale';

import {NativeTimeField} from './nativePickers';
import {PickerLocaleProvider} from './pickerLocaleProvider';
import {selectableStyles} from './selectableStyles';
import TimeField from './timeField';
import type {TimeFieldProps} from './types';
import {useHasPlatformPicker} from './useHasPlatformPicker';

const MINUTE_STEP = 5;
const MENU_OFFSET = 4;

type TimePickerProps = Omit<TimeFieldProps, 'withSeconds' | 'onBlur'>;

/**
 * A time field with a menu to select the time from. The menu has minutes in steps, any
 * other minute can be typed.
 *
 * Unlike the other pickers this doesn't load on demand, so only import it from code that
 * does, such as a page.
 */
export function TimePicker(props: TimePickerProps) {
  if (useHasPlatformPicker()) {
    return <NativeTimeField {...props} />;
  }
  return (
    <PickerLocaleProvider>
      <TimeFieldWithMenu {...props} />
    </PickerLocaleProvider>
  );
}

function TimeFieldWithMenu(props: TimePickerProps) {
  const {'aria-label': label, disabled, value, onChange} = props;
  const theme = useTheme();
  const {
    isOpen,
    state,
    triggerProps: {ref: setFieldElement},
    overlayProps,
  } = useOverlay({
    position: 'bottom-end',
    offset: MENU_OFFSET,
    shouldApplyMinWidth: false,
  });

  return (
    <Container position="relative" width="100%" ref={setFieldElement}>
      <TimeField {...props} />
      <MenuButton
        size="zero"
        variant="transparent"
        icon={<IconClock />}
        aria-label={t('Select a time')}
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        disabled={disabled}
        onClick={state.toggle}
      />
      {isOpen && (
        <PositionWrapper zIndex={theme.zIndex.dropdown} {...overlayProps}>
          <Overlay role="dialog" aria-label={label}>
            <FocusScope contain restoreFocus>
              <TimeMenu value={value} onChange={onChange} />
            </FocusScope>
          </Overlay>
        </PositionWrapper>
      )}
    </Container>
  );
}

function TimeMenu({value, onChange}: Pick<TimePickerProps, 'onChange' | 'value'>) {
  const clock = useClock();
  const {hour, minute} = parseTime(value);
  const hourFormatter = useDateFormatter({
    hour: 'numeric',
    hour12: true,
    timeZone: 'UTC',
  });

  const setTime = (fields: {hour?: number; minute?: number}) =>
    onChange(new Time(hour, minute).set(fields).toString().slice(0, 5));

  const isPm = hour >= 12;
  const firstHour = clock === '12' && isPm ? 12 : 0;
  const hours = Array.from({length: clock === '12' ? 12 : 24}, (_, i) => {
    const hourOfDay = firstHour + i;
    const label = clock === '12' ? hourOfDay % 12 || 12 : hourOfDay;
    return {value: hourOfDay, label: padNumber(label)};
  });

  const steps = Array.from({length: 60 / MINUTE_STEP}, (_, i) => i * MINUTE_STEP);
  const minutes = [...new Set([...steps, minute])].sort((a, b) => a - b);

  const getPeriodName = (hourOfDay: number) =>
    hourFormatter
      .formatToParts(new Date(Date.UTC(2000, 0, 1, hourOfDay)))
      .find(part => part.type === 'dayPeriod')?.value ?? '';

  return (
    <Flex
      padding="xs"
      gap="xs"
      // The columns stop these keys from bubbling
      onKeyDownCapture={e => {
        const direction = {ArrowLeft: -1, ArrowRight: 1}[e.key];
        if (!direction) {
          return;
        }
        e.preventDefault();
        e.stopPropagation();
        const columns = [...e.currentTarget.children];
        const index = columns.findIndex(column => column.contains(e.target as Element));
        columns[index + direction]
          ?.querySelector<HTMLElement>('[aria-selected="true"]')
          ?.focus();
      }}
    >
      <Column
        autoFocus
        aria-label={t('Hour')}
        value={hour}
        options={hours}
        onChange={newHour => setTime({hour: newHour})}
      />
      <Column
        aria-label={t('Minute')}
        value={minute}
        options={minutes.map(option => ({value: option, label: padNumber(option)}))}
        onChange={newMinute => setTime({minute: newMinute})}
      />
      {clock === '12' && (
        <Column
          aria-label={t('AM or PM')}
          value={isPm ? 12 : 0}
          options={[0, 12].map(option => ({value: option, label: getPeriodName(option)}))}
          onChange={period => setTime({hour: (hour % 12) + period})}
        />
      )}
    </Flex>
  );
}

function padNumber(value: number) {
  return String(value).padStart(2, '0');
}

interface ColumnProps {
  'aria-label': string;
  onChange: (value: number) => void;
  options: Array<{label: string; value: number}>;
  value: number;
  autoFocus?: boolean;
}

function Column({value, options, onChange, autoFocus, ...props}: ColumnProps) {
  const ref = useRef<HTMLUListElement>(null);
  const listProps = {
    ...props,
    autoFocus,
    items: options,
    children: (option: ColumnProps['options'][number]) => (
      <Item key={option.value}>{option.label}</Item>
    ),
    selectionMode: 'single' as const,
    // Select options while the arrow keys move through them
    selectionBehavior: 'replace' as const,
    disallowEmptySelection: true,
    selectedKeys: [String(value)],
    onSelectionChange: (keys: 'all' | Set<React.Key>) => {
      const [key] = keys;
      if (key !== undefined) {
        onChange(Number(key));
      }
    },
  };
  const state = useListState(listProps);
  const {listBoxProps} = useListBox(listProps, state, ref);

  // Start with the selected option in the middle
  useLayoutEffect(() => {
    const list = ref.current;
    const selected = list?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (list && selected) {
      list.scrollTop =
        selected.offsetTop - (list.clientHeight - selected.offsetHeight) / 2;
    }
  }, []);

  return (
    <List
      {...listBoxProps}
      as="ul"
      ref={ref}
      position="relative"
      gap="2xs"
      padding="xs"
      maxHeight="236px"
      overflowY="auto"
    >
      {Array.from(state.collection, item => (
        <Option key={item.key} item={item} state={state} />
      ))}
    </List>
  );
}

function Option({item, state}: {item: Node<unknown>; state: ListState<unknown>}) {
  const ref = useRef<HTMLLIElement>(null);
  const {optionProps, isSelected} = useOption({key: item.key}, state, ref);

  return (
    <OptionCell {...optionProps} ref={ref} isSelected={isSelected}>
      {item.rendered}
    </OptionCell>
  );
}

const MenuButton = styled(Button)`
  position: absolute;
  top: 50%;
  right: ${p => p.theme.space.sm};
  transform: translateY(-50%);
  padding: ${p => p.theme.space.xs};
`;

const List = styled(Stack)`
  margin: 0;
  list-style: none;
  outline: none;
  scrollbar-width: none;
`;

const OptionCell = styled('li')<{isSelected: boolean}>`
  ${selectableStyles}
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 44px;
  height: 32px;
  font-family: ${p => p.theme.font.family.mono};
  font-size: ${p => p.theme.font.size.md};
`;
