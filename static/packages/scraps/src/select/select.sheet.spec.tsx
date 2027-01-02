import {createRef, useState} from 'react';
import {act, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import {options, ThemeWrapper} from '../../test/selectFixtures';

import {Select} from './select';
import type {SelectHandle} from './types';

const originalMatchMedia = Object.getOwnPropertyDescriptor(window, 'matchMedia');

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: (media: string): MediaQueryList => ({
      matches: media === '(pointer: coarse)',
      media,
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
      addListener: jest.fn(),
      removeListener: jest.fn(),
      dispatchEvent: jest.fn(),
      onchange: null,
    }),
  });
});

afterAll(() => {
  if (originalMatchMedia) {
    Object.defineProperty(window, 'matchMedia', originalMatchMedia);
  } else {
    Reflect.deleteProperty(window, 'matchMedia');
  }
});

it('opens without focusing the search field and lets a touch user filter and choose', async () => {
  const onChange = jest.fn();
  render(
    <Select aria-label="Fruit" options={options} value={null} onChange={onChange} />,
    {wrapper: ThemeWrapper}
  );

  const trigger = screen.getByRole('button', {name: 'Fruit'});
  await userEvent.pointer({keys: '[TouchA]', target: trigger});
  const dialog = screen.getByRole('dialog', {name: 'Fruit'});
  expect(dialog).toHaveFocus();

  const search = within(dialog).getByRole('searchbox', {name: 'Search options'});
  await userEvent.type(search, 'ch');
  expect(within(dialog).queryByRole('option', {name: 'Apple'})).not.toBeInTheDocument();
  await userEvent.pointer({
    keys: '[TouchA]',
    target: within(dialog).getByRole('option', {name: 'Cherry'}),
  });

  expect(onChange).toHaveBeenCalledWith(options[1]);
  await waitFor(() => expect(trigger).toHaveFocus());
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});

it('moves focus from search to an option and keeps the sheet open for multiple choices', async () => {
  function FruitSelect() {
    const [value, setValue] = useState<string[]>(['apple']);
    return (
      <Select
        aria-label="Fruit"
        multiple
        options={options}
        value={value}
        onChange={choices => setValue(choices.map(choice => choice.value))}
      />
    );
  }
  render(<FruitSelect />, {wrapper: ThemeWrapper});

  const trigger = screen.getByRole('button', {name: 'Fruit'});
  await userEvent.tab();
  await userEvent.keyboard('{Enter}');
  const dialog = screen.getByRole('dialog', {name: 'Fruit'});
  const search = within(dialog).getByRole('searchbox', {name: 'Search options'});
  await userEvent.type(search, 'ch{ArrowDown}');
  const cherry = within(dialog).getByRole('option', {name: 'Cherry'});
  expect(cherry).toHaveFocus();
  await userEvent.keyboard('{Enter}');

  expect(cherry).toHaveAttribute('aria-selected', 'true');
  expect(search).toHaveValue('');

  await userEvent.type(search, 'ch{Enter}');
  expect(cherry).toHaveAttribute('aria-selected', 'false');
  const apple = within(dialog).getByRole('option', {name: 'Apple', selected: true});

  await userEvent.pointer({keys: '[TouchA]', target: apple});
  expect(apple).toHaveAttribute('aria-selected', 'false');

  await userEvent.keyboard('{Escape}');
  await waitFor(() => expect(trigger).toHaveFocus());
});

it('selects the highlighted choice when pressing Enter in an empty search', async () => {
  const onChange = jest.fn();
  render(
    <Select aria-label="Fruit" options={options} value="cherry" onChange={onChange} />,
    {wrapper: ThemeWrapper}
  );

  await userEvent.click(screen.getByRole('button', {name: 'Fruit'}));
  await userEvent.click(screen.getByRole('searchbox', {name: 'Search options'}));
  await userEvent.keyboard('{Enter}');

  expect(onChange).toHaveBeenCalledWith(options[1]);
});

it('moves focus from an empty search to the highlighted choice on Arrow Down', async () => {
  render(
    <Select aria-label="Fruit" options={options} value="cherry" onChange={jest.fn()} />,
    {wrapper: ThemeWrapper}
  );

  await userEvent.click(screen.getByRole('button', {name: 'Fruit'}));
  await userEvent.click(screen.getByRole('searchbox', {name: 'Search options'}));
  await userEvent.keyboard('{ArrowDown}');

  expect(screen.getByRole('option', {name: 'Cherry', selected: true})).toHaveFocus();
});

it('supports controlled search and creates a choice with Enter', async () => {
  const onCreateOption = jest.fn();
  function FruitSelect() {
    const [query, setQuery] = useState('');
    return (
      <Select
        aria-label="Fruit"
        options={options}
        value={null}
        creatable
        inputValue={query}
        onInputChange={setQuery}
        onCreateOption={onCreateOption}
        onChange={jest.fn()}
      />
    );
  }
  render(<FruitSelect />, {wrapper: ThemeWrapper});

  await userEvent.click(screen.getByRole('button', {name: 'Fruit'}));
  await userEvent.type(screen.getByRole('searchbox', {name: 'Search options'}), 'Pear');
  expect(screen.getByRole('option', {name: 'Create "Pear"'})).toBeInTheDocument();
  await userEvent.keyboard('{Enter}');
  expect(onCreateOption).toHaveBeenCalledWith('Pear');
});

it('omits the search field when search is disabled', async () => {
  render(
    <Select
      aria-label="Fruit"
      options={options}
      searchable={false}
      value="apple"
      onChange={jest.fn()}
    />,
    {wrapper: ThemeWrapper}
  );

  await userEvent.click(screen.getByRole('button', {name: 'Fruit'}));
  const dialog = screen.getByRole('dialog', {name: 'Fruit'});
  expect(within(dialog).queryByRole('searchbox')).not.toBeInTheDocument();
  await userEvent.tab();
  expect(
    within(dialog).getByRole('option', {name: 'Apple', selected: true})
  ).toHaveFocus();
});

it('keeps the scrolled position when an option first receives focus', async () => {
  const onChange = jest.fn();
  render(
    <Select aria-label="Fruit" options={options} value={null} onChange={onChange} />,
    {wrapper: ThemeWrapper}
  );

  await userEvent.click(screen.getByRole('button', {name: 'Fruit'}));
  const listbox = screen.getByRole('listbox', {name: 'Options'});
  const option = within(listbox).getByRole('option', {name: 'Cherry'});
  listbox.scrollTop = 100;
  fireEvent.scroll(listbox);
  const user = userEvent.setup();
  await user.pointer({keys: '[MouseLeft>]', target: option});
  expect(option).toHaveFocus();
  expect(listbox.scrollTop).toBe(100);
  await user.pointer('[/MouseLeft]');
  expect(onChange).toHaveBeenCalledWith(options[1]);
});

it('restores focus on dismiss without reopening a sheet that opens on focus', async () => {
  const onFocus = jest.fn();
  const onOpenChange = jest.fn();
  render(
    <Select
      aria-label="Fruit"
      options={options}
      searchable
      openMenuOnFocus
      value={null}
      onChange={jest.fn()}
      onFocus={onFocus}
      onOpenChange={onOpenChange}
    />,
    {wrapper: ThemeWrapper}
  );

  const trigger = screen.getByRole('button', {name: 'Fruit'});
  await userEvent.tab();
  expect(screen.getByRole('dialog', {name: 'Fruit'})).toHaveFocus();
  await userEvent.keyboard('{Escape}');
  await waitFor(() => expect(trigger).toHaveFocus());
  expect(onFocus).toHaveBeenCalledTimes(1);
  expect(onOpenChange.mock.calls).toEqual([[true], [false]]);
});

it('opens on the next focus when the trigger was disabled during dismissal', async () => {
  const onFocus = jest.fn();
  const onOpenChange = jest.fn();
  const props = {
    'aria-label': 'Fruit',
    options,
    searchable: true as const,
    openMenuOnFocus: true,
    onFocus,
    onOpenChange,
    value: null,
    onChange: jest.fn(),
  };
  const {rerender} = render(<Select {...props} isOpen={false} />, {
    wrapper: ThemeWrapper,
  });
  await userEvent.tab();
  expect(onOpenChange).toHaveBeenCalledWith(true);
  rerender(<Select {...props} isOpen />);
  expect(screen.getByRole('dialog')).toHaveFocus();

  rerender(<Select {...props} isOpen={false} disabled />);
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  // React Aria restores focus one frame after the sheet unmounts. Let that happen
  // while the trigger is disabled, or it takes focus and the next Tab leaves it.
  await act(() => new Promise<void>(resolve => requestAnimationFrame(() => resolve())));
  rerender(<Select {...props} isOpen={false} />);
  await userEvent.tab();
  expect(onFocus).toHaveBeenCalledTimes(2);
  expect(onOpenChange.mock.calls).toEqual([[true], [true]]);
});

it('keeps an editable input in closed mode', async () => {
  const onInputChange = jest.fn();
  render(
    <Select
      aria-label="Emails"
      multiple
      creatable
      mode="closed"
      options={[]}
      value={[]}
      onChange={jest.fn()}
      onInputChange={onInputChange}
    />,
    {wrapper: ThemeWrapper}
  );

  const input = screen.getByRole('combobox', {name: 'Emails'});
  await userEvent.type(input, 'a');
  expect(onInputChange).toHaveBeenCalledWith('a', 'input');
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});

it('keeps the trigger when a controlled sheet opens', () => {
  const props = {'aria-label': 'Fruit', options, value: null, onChange: jest.fn()};
  const {rerender} = render(<Select {...props} isOpen={false} />, {
    wrapper: ThemeWrapper,
  });

  const trigger = screen.getByRole('button', {name: 'Fruit'});
  rerender(<Select {...props} isOpen />);

  expect(screen.getByRole('dialog', {name: 'Fruit'})).toBeInTheDocument();
  expect(trigger).toBeInTheDocument();
});

it('keeps inline options below an editable input', () => {
  render(
    <Select
      aria-label="Fruit"
      mode="inline"
      options={options}
      value={null}
      onChange={jest.fn()}
    />,
    {wrapper: ThemeWrapper}
  );

  expect(screen.getByRole('combobox', {name: 'Fruit'})).toBeInTheDocument();
  expect(screen.getByRole('listbox')).toBeInTheDocument();
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});

it('closes the sheet when the handle blurs', async () => {
  const ref = createRef<SelectHandle>();
  render(
    <Select
      ref={ref}
      aria-label="Fruit"
      options={options}
      value={null}
      onChange={jest.fn()}
    />,
    {wrapper: ThemeWrapper}
  );

  await userEvent.click(screen.getByRole('button', {name: 'Fruit'}));
  expect(screen.getByRole('dialog', {name: 'Fruit'})).toBeInTheDocument();

  act(() => ref.current?.blur());
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
});

it('closes the sheet when disabled and keeps it closed when enabled again', async () => {
  const props = {'aria-label': 'Fruit', options, value: null, onChange: () => {}};
  const {rerender} = render(<Select {...props} />, {wrapper: ThemeWrapper});

  await userEvent.pointer({
    keys: '[TouchA]',
    target: screen.getByRole('button', {name: 'Fruit'}),
  });
  expect(screen.getByRole('dialog', {name: 'Fruit'})).toBeInTheDocument();

  rerender(<Select {...props} disabled />);
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

  rerender(<Select {...props} />);
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});
