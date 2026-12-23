import {Fragment, useState} from 'react';
import type * as React from 'react';
import {ThemeProvider} from '@emotion/react';
import {getFocusableTreeWalker} from '@react-aria/focus';
import {IconStar} from '@sentry/icons/star';
import {act, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {userEvent} from '@testing-library/user-event';
import {expectTypeOf} from 'expect-type';

import {DropdownMenu, type DropdownMenuProps} from '@sentry/scraps/dropdownMenu';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {lightTheme} from '@sentry/scraps/theme';

describe('DropdownMenu', () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  it.each(['root menu', 'submenu'])(
    'lets a tooltip link handle a click in a %s',
    async menu => {
      const onAction = jest.fn();
      const onLinkClick = jest.fn((event: React.MouseEvent) => event.preventDefault());
      const item = {
        key: 'apple',
        label: 'Apple',
        onAction,
        tooltip: (
          <a href="#apples" onClick={onLinkClick}>
            Apple docs
          </a>
        ),
      };
      render(
        <DropdownMenu
          triggerLabel="Fruit"
          items={
            menu === 'root menu'
              ? [item]
              : [{key: 'more', label: 'More', submenu: true, children: [item]}]
          }
        />,
        {wrapper: ThemeWrapper}
      );

      const trigger = screen.getByRole('button', {name: 'Fruit'});
      await userEvent.click(trigger);
      if (menu === 'submenu') {
        await userEvent.hover(screen.getByRole('menuitem', {name: 'More'}));
      }
      const menuItem = await screen.findByRole('menuitemradio', {name: 'Apple'});
      await userEvent.hover(menuItem);

      const link = await screen.findByRole('link', {name: 'Apple docs'});
      await userEvent.click(link);

      expect(link).toHaveFocus();
      expect(onLinkClick).toHaveBeenCalledTimes(1);
      expect(menuItem).toBeInTheDocument();
      expect(onAction).not.toHaveBeenCalled();

      await userEvent.click(document.body);
      expect(trigger).toHaveAttribute('aria-expanded', 'false');
    }
  );

  it.each(['default', 'custom'])(
    'identifies the menu popup on the %s trigger',
    async trigger => {
      const items = [{key: 'project', label: 'Project'}];
      render(
        trigger === 'custom' ? (
          <DropdownMenu
            items={items}
            trigger={props => (
              <OverlayTrigger.IconButton
                {...props}
                icon={<IconStar />}
                aria-label="More projects"
              />
            )}
          />
        ) : (
          <DropdownMenu items={items} triggerLabel="More projects" />
        ),
        {wrapper: ThemeWrapper}
      );

      const button = screen.getByRole('button', {name: 'More projects'});
      expect(button).toHaveAttribute('aria-haspopup', 'true');
      expect(button).toHaveAttribute('aria-expanded', 'false');

      await userEvent.click(button);

      expect(button).toHaveAttribute('aria-haspopup', 'true');
      expect(button).toHaveAttribute('aria-expanded', 'true');
      expect(screen.getByRole('menu')).toBeInTheDocument();
    }
  );

  it('matches letters in order in a searchable root menu', async () => {
    render(
      <DropdownMenu
        triggerLabel="Projects"
        search={{placeholder: 'Search projects'}}
        items={[
          {key: 'javascript', label: 'javascript'},
          {key: 'python', label: 'python'},
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Projects'}));
    await userEvent.type(
      screen.getByRole('searchbox', {name: 'Search projects'}),
      'PTHN'
    );

    expect(screen.getByRole('menuitemradio', {name: 'python'})).toBeInTheDocument();
    expect(
      screen.queryByRole('menuitemradio', {name: 'javascript'})
    ).not.toBeInTheDocument();
  });

  it('keeps presses on a trailing action from selecting its menu item', async () => {
    const originalPointerEvent = window.PointerEvent;
    Object.defineProperty(window, 'PointerEvent', {
      configurable: true,
      value: MouseEvent,
    });
    const onAction = jest.fn();
    const onTrailingClick = jest.fn();
    try {
      render(
        <DropdownMenu
          triggerLabel="Projects"
          items={[
            {
              key: 'project',
              label: 'Project',
              onAction,
              trailingAction: {
                icon: <IconStar />,
                label: 'Bookmark',
                onAction: onTrailingClick,
              },
            },
          ]}
        />,
        {wrapper: ThemeWrapper}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Projects'}));
      await userEvent.click(screen.getByRole('button', {name: 'Bookmark'}));

      expect(onTrailingClick).toHaveBeenCalledTimes(1);
      expect(onAction).not.toHaveBeenCalled();
      expect(screen.getByRole('menuitemradio', {name: 'Project'})).toBeInTheDocument();

      await userEvent.click(screen.getByRole('menuitemradio', {name: 'Project'}));
      expect(onAction).toHaveBeenCalledTimes(1);
    } finally {
      Object.defineProperty(window, 'PointerEvent', {
        configurable: true,
        value: originalPointerEvent,
      });
    }
  });

  it('treats hovering a trailing action as hovering its item', async () => {
    const user = userEvent.setup();
    render(
      <DropdownMenu
        triggerLabel="Projects"
        items={[
          {key: 'other', label: 'Other'},
          {
            key: 'project',
            label: 'Project',
            trailingAction: {icon: <IconStar />, label: 'Bookmark', onAction: jest.fn()},
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await user.click(screen.getByRole('button', {name: 'Projects'}));
    await user.hover(screen.getByRole('menuitemradio', {name: 'Other'}));
    await user.hover(screen.getByRole('button', {name: 'Bookmark'}));

    // The focused item is the highlighted one.
    expect(screen.getByRole('menuitemradio', {name: 'Project'})).toHaveFocus();
  });

  it('closes a sibling submenu when a trailing action is hovered and pressed', async () => {
    const user = userEvent.setup();
    const onTrailingClick = jest.fn();
    render(
      <DropdownMenu
        triggerLabel="Projects"
        items={[
          {
            key: 'all-projects',
            label: 'All Projects',
            submenu: true,
            children: [{key: 'other-project', label: 'Other Project'}],
          },
          {
            key: 'project',
            label: 'Project',
            trailingAction: {
              icon: <IconStar />,
              label: 'Bookmark',
              onAction: onTrailingClick,
            },
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await user.click(screen.getByRole('button', {name: 'Projects'}));
    await user.hover(screen.getByRole('menuitem', {name: 'All Projects'}));
    const child = await screen.findByRole('menuitemradio', {name: 'Other Project'});

    // Hovering the trailing action hovers its item, which closes the sibling
    // submenu, and the press still reaches the trailing action.
    const star = screen.getByRole('button', {name: 'Bookmark'});
    await user.hover(star);
    await waitFor(() => expect(child).not.toBeInTheDocument());
    expect(screen.getByRole('menuitemradio', {name: 'Project'})).toHaveFocus();

    await user.click(star);

    expect(onTrailingClick).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('menuitemradio', {name: 'Project'})).toBeInTheDocument();
  });

  it('keeps keyboard activation of a trailing action from selecting its menu item', async () => {
    const onAction = jest.fn();
    const onTrailingClick = jest.fn();

    render(
      <DropdownMenu
        triggerLabel="Projects"
        items={[
          {
            key: 'project',
            label: 'Project',
            onAction,
            trailingAction: {
              icon: <IconStar />,
              label: 'Bookmark',
              onAction: onTrailingClick,
            },
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Projects'}));
    await userEvent.keyboard('{ArrowRight}');
    expect(screen.getByRole('button', {name: 'Bookmark'})).toHaveFocus();
    await userEvent.keyboard('{Enter}');

    expect(onTrailingClick).toHaveBeenCalled();
    expect(onAction).not.toHaveBeenCalled();
    expect(screen.getByRole('menuitemradio', {name: 'Project'})).toBeInTheDocument();
  });

  it('keeps a busy trailing action focusable and ignores its activation', async () => {
    const onTrailingClick = jest.fn();

    render(
      <DropdownMenu
        triggerLabel="Projects"
        items={[
          {
            key: 'project',
            label: 'Project',
            trailingAction: {
              icon: <IconStar />,
              label: 'Bookmark',
              busy: true,
              onAction: onTrailingClick,
            },
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Projects'}));
    await userEvent.keyboard('{ArrowRight}');
    const bookmark = screen.getByRole('button', {name: 'Bookmark'});
    expect(bookmark).toHaveFocus();
    expect(bookmark).toHaveAttribute('aria-busy', 'true');
    await userEvent.keyboard('{Enter}');

    expect(onTrailingClick).not.toHaveBeenCalled();
  });

  it('moves keyboard focus between a menu item and its trailing action', async () => {
    const onAction = jest.fn();
    const onTrailingClick = jest.fn();

    render(
      <DropdownMenu
        triggerLabel="Projects"
        items={[
          {
            key: 'project',
            label: 'Project',
            onAction,
            trailingAction: {
              icon: <IconStar />,
              label: 'Bookmark',
              onAction: onTrailingClick,
            },
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Projects'}));
    const row = screen.getByRole('menuitemradio', {name: 'Project'});
    const bookmark = screen.getByRole('button', {name: 'Bookmark'});
    expect(row).toHaveFocus();

    await userEvent.keyboard('{ArrowRight}');
    expect(bookmark).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    expect(onTrailingClick).toHaveBeenCalled();
    expect(onAction).not.toHaveBeenCalled();

    await userEvent.keyboard('{ArrowLeft}');
    expect(row).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    expect(onAction).toHaveBeenCalledTimes(1);
  });

  it.each(['click', '{Enter}', ' '])(
    'opens the menu with %s without activating the row',
    async activation => {
      const onRowClick = jest.fn();

      render(
        <div onClick={onRowClick}>
          <DropdownMenu
            items={[{key: 'duplicate', label: 'Duplicate query'}]}
            triggerLabel="Query actions"
          />
        </div>,
        {wrapper: ThemeWrapper}
      );

      const trigger = screen.getByRole('button', {name: 'Query actions'});
      if (activation === 'click') {
        await userEvent.click(trigger);
      } else {
        trigger.focus();
        await userEvent.keyboard(activation);
      }

      expect(await screen.findByRole('menu')).toBeInTheDocument();
      expect(onRowClick).not.toHaveBeenCalled();
    }
  );

  it('renders a basic menu', async () => {
    const onAction = jest.fn();

    render(
      <DropdownMenu
        items={[
          {key: 'item1', label: 'Item One', details: 'This is the first item', onAction},
          {key: 'item2', label: 'Item Two', details: 'Another description here'},
        ]}
        triggerLabel="This is a Menu"
      />,
      {wrapper: ThemeWrapper}
    );

    // Open the mneu
    await userEvent.click(screen.getByRole('button', {name: 'This is a Menu'}));

    // The menu is open
    expect(screen.getByRole('menu')).toBeInTheDocument();

    // There are two menu items
    //
    // TODO(epurkhiser): These should really be menuitem roles NOT
    // menuitemradio's. But react-aria is setting this for us (probably because
    // the menu has submenus, so we need to be able to "select" them). We
    // should figure out how to tell it that this menu does not allow
    expect(screen.getAllByRole('menuitemradio')).toHaveLength(2);

    expect(
      screen.getByRole('menuitemradio', {name: 'Item One'})
    ).toHaveAccessibleDescription('This is the first item');

    expect(
      screen.getByRole('menuitemradio', {name: 'Item Two'})
    ).toHaveAccessibleDescription('Another description here');

    const actionItem = screen.getByRole('menuitemradio', {name: 'Item One'});
    expect(actionItem).not.toHaveAttribute('href');

    await userEvent.click(actionItem);
    expect(onAction).toHaveBeenCalled();
  });

  it('caps a trigger-width menu even when it does not match the trigger width', async () => {
    render(
      <DropdownMenu
        items={[{key: 'item1', label: 'Item One'}]}
        triggerLabel="Menu"
        shouldApplyMinWidth={false}
        maxMenuWidth="trigger"
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Menu'}));

    expect(screen.getByTestId('dropdown-menu-overlay')).toHaveStyle({
      maxWidth: 'min(100%, 100%)',
    });
  });

  it('leaves selection state to individual items', () => {
    expectTypeOf<DropdownMenuProps>().not.toHaveProperty('selectedKeys');
    expectTypeOf<DropdownMenuProps>().not.toHaveProperty('defaultSelectedKeys');
    expectTypeOf<DropdownMenuProps>().not.toHaveProperty('onSelectionChange');
    expectTypeOf<DropdownMenuProps>().not.toHaveProperty('disallowEmptySelection');
  });

  it('checks only the items marked as selected', async () => {
    render(
      <DropdownMenu
        items={[
          {key: 'one', label: 'Item One', isSelected: true},
          {key: 'two', label: 'Item Two', isSelected: false},
          {key: 'three', label: 'Item Three'},
        ]}
        triggerLabel="Menu"
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Menu'}));

    expect(screen.getByRole('menuitemradio', {name: 'Item One'})).toBeChecked();
    expect(screen.getByRole('menuitemradio', {name: 'Item Two'})).not.toBeChecked();
  });

  it('does not report ordinary actions as selections through spread props', async () => {
    const onAction = jest.fn();
    const onSelectionChange = jest.fn();
    const props = {triggerLabel: 'Columns', onSelectionChange};
    render(
      <DropdownMenu
        {...props}
        selectionMode="multiple"
        closeOnSelect={false}
        items={[
          {key: 'status', label: 'Status', isSelected: true},
          {key: 'reset', label: 'Reset', selectable: false, onAction},
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Columns'}));
    await userEvent.click(screen.getByRole('menuitem', {name: 'Reset'}));
    expect(onAction).toHaveBeenCalledTimes(1);
    expect(onSelectionChange).not.toHaveBeenCalled();
    expect(screen.getByRole('menuitemcheckbox', {name: 'Status'})).toBeChecked();
  });

  it('defaults to unchecked checkboxes except for links and submenu triggers', async () => {
    render(
      <DropdownMenu
        triggerLabel="Columns"
        selectionMode="multiple"
        items={[
          {key: 'status', label: 'Status'},
          {key: 'owner', label: 'Owner', isSelected: false},
          {key: 'settings', label: 'Settings', to: '/settings'},
          {key: 'docs', label: 'Docs', externalHref: 'https://example.com'},
          {
            key: 'dates',
            label: 'Dates',
            disabled: true,
            submenu: true,
            isSelected: true,
            children: [{key: 'date', label: 'Date'}],
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Columns'}));
    expect(screen.getByRole('menuitemcheckbox', {name: 'Status'})).not.toBeChecked();
    expect(screen.getByRole('menuitemcheckbox', {name: 'Owner'})).not.toBeChecked();
    for (const name of ['Settings', 'Docs', 'Dates']) {
      const item = screen.getByRole('menuitem', {name});
      expect(item.ariaChecked).toBeNull();
    }
  });

  it('exposes selection to item details without adding a second focus target', async () => {
    render(
      <DropdownMenu
        triggerLabel="Columns"
        selectionMode="multiple"
        items={[
          {
            key: 'status',
            label: 'Status',
            isSelected: true,
            details: ({isSelected}) => (isSelected ? 'Visible' : 'Hidden'),
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Columns'}));
    const status = screen.getByRole('menuitemcheckbox', {name: 'Status'});
    expect(getFocusableTreeWalker(status).nextNode()).toBeNull();
    expect(status).toHaveAccessibleDescription('Visible');
  });

  it('keeps the menu open on checkbox clicks and closes it on Enter or an action', async () => {
    render(
      <DropdownMenu
        triggerLabel="Columns"
        selectionMode="multiple"
        items={[
          {key: 'status', label: 'Status'},
          {key: 'reset', label: 'Reset', selectable: false},
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    const trigger = screen.getByRole('button', {name: 'Columns'});
    await userEvent.click(trigger);
    const status = screen.getByRole('menuitemcheckbox', {name: 'Status'});
    await userEvent.click(status);
    expect(status).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    await userEvent.click(trigger);
    await userEvent.click(screen.getByRole('menuitem', {name: 'Reset'}));
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('allows multiple selections in the root menu without changing the submenu default', async () => {
    render(
      <DropdownMenu
        triggerLabel="View options"
        selectionMode="multiple"
        items={[
          {key: 'status', label: 'Status', isSelected: true},
          {key: 'owner', label: 'Owner', isSelected: true},
          {
            key: 'sort',
            label: 'Sort by',
            submenu: true,
            children: [{key: 'date', label: 'Date', isSelected: true}],
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'View options'}));
    expect(screen.getByRole('menuitemcheckbox', {name: 'Status'})).toBeChecked();
    expect(screen.getByRole('menuitemcheckbox', {name: 'Owner'})).toBeChecked();

    await userEvent.hover(screen.getByRole('menuitem', {name: 'Sort by'}));
    expect(await screen.findByRole('menuitemradio', {name: 'Date'})).toBeChecked();
  });

  it('allows multiple selections in a submenu', async () => {
    function ColumnsMenu() {
      const [showStatus, setShowStatus] = useState(false);
      return (
        <DropdownMenu
          triggerLabel="Menu"
          items={[
            {
              key: 'columns',
              label: 'Columns',
              submenu: {selectionMode: 'multiple'},
              children: [
                {key: 'name', label: 'Name', isSelected: true},
                {
                  key: 'status',
                  label: 'Status',
                  isSelected: showStatus,
                  onAction: () => setShowStatus(value => !value),
                },
                {
                  key: 'reset',
                  label: 'Reset',
                  selectable: false,
                  closeOnSelect: false,
                  onAction: () => setShowStatus(false),
                },
              ],
            },
          ]}
        />
      );
    }

    render(<ColumnsMenu />, {wrapper: ThemeWrapper});

    await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
    const columns = screen.getByRole('menuitem', {name: 'Columns'});
    await waitFor(() => expect(columns).toHaveFocus());
    await userEvent.keyboard('{ArrowRight}');
    const name = await screen.findByRole('menuitemcheckbox', {name: 'Name'});
    await waitFor(() => expect(name).toHaveFocus());
    expect(name).toBeChecked();

    const status = screen.getByRole('menuitemcheckbox', {name: 'Status'});
    expect(status).not.toBeChecked();
    await userEvent.keyboard('{ArrowDown} ');
    expect(status).toBeChecked();
    expect(name).toBeChecked();
    expect(status).toHaveFocus();

    const reset = screen.getByRole('menuitem', {name: 'Reset'});
    expect(reset.ariaChecked).toBeNull();
    await userEvent.click(reset);
    expect(status).not.toBeChecked();
    expect(reset.ariaChecked).toBeNull();

    await userEvent.keyboard('{Escape}');
    expect(columns).toHaveFocus();
  });

  it('lets submenus and individual items override closeOnSelect', async () => {
    render(
      <DropdownMenu
        triggerLabel="View options"
        closeOnSelect={false}
        items={[
          {
            key: 'columns',
            label: 'Columns',
            submenu: {selectionMode: 'multiple', closeOnSelect: true},
            children: [
              {key: 'status', label: 'Status', closeOnSelect: false},
              {key: 'owner', label: 'Owner'},
            ],
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'View options'}));
    await userEvent.hover(screen.getByRole('menuitem', {name: 'Columns'}));
    await userEvent.click(await screen.findByRole('menuitemcheckbox', {name: 'Status'}));
    await userEvent.click(screen.getByRole('menuitemcheckbox', {name: 'Owner'}));
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('renders disabled items', async () => {
    const onAction = jest.fn();

    render(
      <DropdownMenu
        items={[{key: 'item1', label: 'Item One', disabled: true, onAction}]}
        triggerLabel="Menu"
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Menu'}));

    const menuItem = screen.getByRole('menuitemradio', {name: 'Item One'});

    // RTL doesn't support toBeDisabled for aria-disabled
    //
    // See: https://github.com/testing-library/jest-dom/issues/144#issuecomment-577235097
    expect(menuItem).toHaveAttribute('aria-disabled', 'true');

    await userEvent.click(menuItem);
    expect(onAction).not.toHaveBeenCalled();
  });

  it('can be dismissed', async () => {
    render(
      <Fragment>
        <DropdownMenu items={[{key: 'item1', label: 'Item One'}]} triggerLabel="Menu A" />
        <DropdownMenu items={[{key: 'item2', label: 'Item Two'}]} triggerLabel="Menu B" />
      </Fragment>,
      {wrapper: ThemeWrapper}
    );

    // Can be dismissed by clicking outside
    await userEvent.click(screen.getByRole('button', {name: 'Menu A'}));
    expect(
      await screen.findByRole('menuitemradio', {name: 'Item One'})
    ).toBeInTheDocument();
    await userEvent.click(document.body);
    await waitFor(() => {
      expect(
        screen.queryByRole('menuitemradio', {name: 'Item One'})
      ).not.toBeInTheDocument();
    });

    // Can be dismissed by pressing Escape
    await userEvent.click(screen.getByRole('button', {name: 'Menu A'}));
    expect(
      await screen.findByRole('menuitemradio', {name: 'Item One'})
    ).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    await waitFor(() => {
      expect(
        screen.queryByRole('menuitemradio', {name: 'Item One'})
      ).not.toBeInTheDocument();
    });

    // When menu A is open, clicking once on menu B's trigger button closes menu A and
    // then opens menu B
    await userEvent.click(screen.getByRole('button', {name: 'Menu A'}));
    expect(screen.getByRole('menuitemradio', {name: 'Item One'})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Menu B'}));
    await waitFor(() => {
      expect(
        screen.queryByRole('menuitemradio', {name: 'Item One'})
      ).not.toBeInTheDocument();
    });
    expect(
      await screen.findByRole('menuitemradio', {name: 'Item Two'})
    ).toBeInTheDocument();
  });

  it('renders submenus', async () => {
    const onAction = jest.fn();
    const onOpenChange = jest.fn();

    render(
      <DropdownMenu
        items={[
          {
            key: 'item1',
            label: 'Item',
            submenu: true,
            children: [{key: 'subitem', label: 'Sub Item', onAction}],
          },
          {key: 'item2', label: 'Item Two'},
        ]}
        triggerLabel="Menu"
        onOpenChange={onOpenChange}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
    expect(onOpenChange).toHaveBeenCalledTimes(1);

    // Sub item won't be visible until we hover over its parent
    expect(
      screen.queryByRole('menuitemradio', {name: 'Sub Item'})
    ).not.toBeInTheDocument();

    const parentItem = screen.getByRole('menuitem', {name: 'Item'});

    expect(parentItem).toHaveAttribute('aria-expanded', 'false');

    await userEvent.hover(parentItem);

    // The sub item is visible after the hover delay
    const subItem = await screen.findByRole('menuitemradio', {name: 'Sub Item'});
    expect(subItem).toBeInTheDocument();

    // Menu does not close when hovering over it
    await userEvent.unhover(parentItem);
    await userEvent.hover(subItem);
    expect(subItem).toBeInTheDocument();

    // Menu is closed when hovering the other menu item. React Aria blocks
    // pointer events on the parent menu while the pointer heads toward the
    // submenu, which jsdom's zero-size layout always reports.
    await userEvent.unhover(subItem);
    const otherItem = screen.getByRole('menuitemradio', {name: 'Item Two'});
    await userEvent.hover(otherItem, {pointerEventsCheck: 0});
    expect(subItem).not.toBeInTheDocument();
    expect(otherItem).toHaveFocus();

    // Click the menu item
    await userEvent.hover(parentItem);
    await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Sub Item'}));
    expect(onAction).toHaveBeenCalled();

    // Entire menu system is closed
    expect(onOpenChange).toHaveBeenCalledTimes(2);
    expect(screen.getByRole('button', {name: 'Menu'})).toHaveAttribute(
      'aria-expanded',
      'false'
    );

    // ArrowLeft closes the submenu and returns focus to its parent item.
    await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
    expect(onOpenChange).toHaveBeenCalledTimes(3);
    await userEvent.hover(screen.getByRole('menuitem', {name: 'Item'}));
    await userEvent.hover(await screen.findByRole('menuitemradio', {name: 'Sub Item'}));
    await userEvent.keyboard('{ArrowLeft}');
    expect(onOpenChange).toHaveBeenCalledTimes(3);
    expect(screen.getByRole('button', {name: 'Menu'})).toHaveAttribute(
      'aria-expanded',
      'true'
    );
    expect(
      screen.queryByRole('menuitemradio', {name: 'Sub Item'})
    ).not.toBeInTheDocument();
    expect(screen.getByRole('menuitem', {name: 'Item'})).toHaveFocus();

    // Clicking outside closes the entire menu system
    await userEvent.hover(screen.getByRole('menuitem', {name: 'Item'}));
    await userEvent.hover(await screen.findByRole('menuitemradio', {name: 'Sub Item'}));
    await userEvent.click(document.body);
    expect(onOpenChange).toHaveBeenCalledTimes(4);
    expect(screen.getByRole('button', {name: 'Menu'})).toHaveAttribute(
      'aria-expanded',
      'false'
    );
  });

  it('keeps a menu that is not dismissable open when clicking outside its submenu', async () => {
    const onOpenChange = jest.fn();

    render(
      <DropdownMenu
        isOpen
        isDismissable={false}
        items={[
          {
            key: 'item',
            label: 'Item',
            submenu: true,
            children: [{key: 'subitem', label: 'Sub Item'}],
          },
        ]}
        triggerLabel="Menu"
        onOpenChange={onOpenChange}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.hover(screen.getByRole('menuitem', {name: 'Item'}));
    expect(
      await screen.findByRole('menuitemradio', {name: 'Sub Item'})
    ).toBeInTheDocument();

    await userEvent.click(document.body);
    expect(onOpenChange).not.toHaveBeenCalled();
    expect(screen.getByRole('menuitemradio', {name: 'Sub Item'})).toBeInTheDocument();
  });

  it('filters a searchable submenu and focuses its search field', async () => {
    const onAction = jest.fn();
    render(
      <DropdownMenu
        triggerLabel="Projects"
        items={[
          {
            key: 'all-projects',
            label: 'All Projects',
            submenu: {
              title: 'All Projects',
              emptyMessage: 'No projects found',
              search: {placeholder: 'Search projects'},
              maxHeight: 240,
            },
            children: [
              {
                key: 'my-projects',
                label: 'My Projects',
                children: [
                  {key: 'javascript', label: 'javascript'},
                  {key: 'sentry', label: 'sentry', onAction},
                ],
              },
            ],
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Projects'}));
    await userEvent.hover(screen.getByRole('menuitem', {name: 'All Projects'}));

    const search = await screen.findByRole('searchbox', {name: 'Search projects'});
    await waitFor(() => expect(search).toHaveFocus());
    expect(screen.getByRole('menuitemradio', {name: 'javascript'})).toBeInTheDocument();
    await userEvent.keyboard('{ArrowDown}{ArrowDown}');
    expect(screen.getByRole('menuitemradio', {name: 'sentry'})).toHaveFocus();
    const menu = screen.getAllByRole('menu').at(-1)!;
    menu.scrollTop = 100;
    await userEvent.keyboard('{ArrowDown}');
    expect(screen.getByRole('menuitemradio', {name: 'javascript'})).toHaveFocus();
    expect(menu.scrollTop).toBe(0);
    await userEvent.keyboard('{ArrowDown}');
    expect(screen.getByRole('menuitemradio', {name: 'sentry'})).toHaveFocus();
    await userEvent.keyboard('{ArrowUp}');
    expect(screen.getByRole('menuitemradio', {name: 'javascript'})).toHaveFocus();
    menu.scrollTop = 100;
    await userEvent.keyboard('{ArrowUp}');
    expect(search).toHaveFocus();
    expect(menu.scrollTop).toBe(0);

    await userEvent.type(search, 'dino');
    expect(screen.getByText('No projects found')).toBeInTheDocument();
    await userEvent.clear(search);
    await userEvent.type(search, 'sentry');
    expect(screen.queryByText('No projects found')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('menuitemradio', {name: 'javascript'})
    ).not.toBeInTheDocument();
    await userEvent.keyboard('{ArrowDown}');
    expect(screen.getByRole('menuitemradio', {name: 'sentry'})).toHaveFocus();
    await userEvent.keyboard('{ArrowUp}');
    expect(search).toHaveFocus();
    await userEvent.keyboard('{ArrowDown}');
    expect(screen.getByRole('menuitemradio', {name: 'sentry'})).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    expect(onAction).toHaveBeenCalledTimes(1);
  });

  it('keeps an empty submenu as a submenu trigger', async () => {
    const onAction = jest.fn();
    render(
      <DropdownMenu
        triggerLabel="Projects"
        items={[
          {
            key: 'all-projects',
            label: 'All Projects',
            onAction,
            submenu: {
              emptyMessage: 'No projects found',
              search: {placeholder: 'Search projects'},
            },
            children: [],
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Projects'}));
    const trigger = screen.getByRole('menuitem', {name: 'All Projects'});
    expect(trigger).toHaveAttribute('aria-haspopup', 'menu');

    await userEvent.hover(trigger);
    const search = await screen.findByRole('searchbox', {name: 'Search projects'});
    await userEvent.type(search, 'sentry');
    expect(await screen.findByText('No projects found')).toBeInTheDocument();

    await userEvent.click(trigger);
    expect(onAction).not.toHaveBeenCalled();
  });

  it('returns from the first enabled item to search when a disabled item comes first', async () => {
    render(
      <DropdownMenu
        triggerLabel="Projects"
        items={[
          {
            key: 'all-projects',
            label: 'All Projects',
            submenu: {search: {placeholder: 'Search projects'}},
            children: [
              {key: 'archived', label: 'archived', disabled: true},
              {key: 'javascript', label: 'javascript'},
              {key: 'sentry', label: 'sentry'},
            ],
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Projects'}));
    await userEvent.hover(screen.getByRole('menuitem', {name: 'All Projects'}));
    const search = await screen.findByRole('searchbox', {name: 'Search projects'});
    await waitFor(() => expect(search).toHaveFocus());

    await userEvent.keyboard('{ArrowDown}');
    expect(screen.getByRole('menuitemradio', {name: 'javascript'})).toHaveFocus();
    await userEvent.keyboard('{ArrowUp}');
    expect(search).toHaveFocus();
  });

  it('preserves cursor navigation and clears a searchable submenu after Escape', async () => {
    render(
      <DropdownMenu
        triggerLabel="Projects"
        items={[
          {
            key: 'all-projects',
            label: 'All Projects',
            submenu: {search: {placeholder: 'Search projects'}},
            children: [
              {key: 'javascript', label: 'javascript'},
              {key: 'sentry', label: 'sentry'},
            ],
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Projects'}));
    await userEvent.hover(screen.getByRole('menuitem', {name: 'All Projects'}));
    const search = await screen.findByRole<HTMLInputElement>('searchbox', {
      name: 'Search projects',
    });
    await userEvent.type(search, 'sentry');
    expect(
      screen.queryByRole('menuitemradio', {name: 'javascript'})
    ).not.toBeInTheDocument();

    await userEvent.keyboard('{ArrowLeft}');
    expect(search).toHaveFocus();
    expect(search.selectionStart).toBe(5);
    expect(search.selectionEnd).toBe(5);
    expect(screen.getByRole('menuitemradio', {name: 'sentry'})).toBeInTheDocument();

    await userEvent.keyboard('{Home}{ArrowLeft}');
    expect(search).toHaveFocus();
    expect(search.selectionStart).toBe(0);

    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('searchbox')).not.toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole('menuitem', {name: 'All Projects'})).toHaveFocus()
    );
    expect(screen.getByRole('button', {name: 'Projects'})).toHaveAttribute(
      'aria-expanded',
      'true'
    );
    await userEvent.hover(screen.getByRole('menuitem', {name: 'All Projects'}));

    expect(await screen.findByRole('searchbox', {name: 'Search projects'})).toHaveValue(
      ''
    );
    expect(screen.getByRole('menuitemradio', {name: 'javascript'})).toBeInTheDocument();
  });

  it('lets Escape cancel IME composition before dismissing a submenu', async () => {
    render(
      <DropdownMenu
        triggerLabel="Projects"
        items={[
          {
            key: 'all-projects',
            label: 'All Projects',
            submenu: {search: {placeholder: 'Search projects'}},
            children: [{key: 'javascript', label: 'javascript'}],
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Projects'}));
    await userEvent.hover(screen.getByRole('menuitem', {name: 'All Projects'}));
    const search = await screen.findByRole('searchbox', {name: 'Search projects'});
    await userEvent.type(search, 'java');

    const escape = new KeyboardEvent('keydown', {
      key: 'Escape',
      isComposing: true,
      bubbles: true,
      cancelable: true,
    });
    search.dispatchEvent(escape);

    expect(escape.defaultPrevented).toBe(false);
    expect(search).toHaveFocus();
    expect(search).toHaveValue('java');
    expect(screen.getByRole('menuitemradio', {name: 'javascript'})).toBeInTheDocument();

    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('searchbox')).not.toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole('menuitem', {name: 'All Projects'})).toHaveFocus()
    );
  });

  it('keeps a submenu open while the pointer moves diagonally toward it', async () => {
    const user = userEvent.setup();
    render(
      <DropdownMenu
        triggerLabel="Menu"
        items={[
          {
            key: 'parent',
            label: 'Parent',
            submenu: true,
            children: [{key: 'child', label: 'Child'}],
          },
          {key: 'sibling', label: 'Sibling'},
        ]}
      />,
      {wrapper: ThemeWrapper}
    );
    await user.click(screen.getByRole('button', {name: 'Menu'}));
    const rootMenu = screen.getByRole('menu');

    // jsdom has no layout. Place the root menu on the left and its submenu
    // on the right, which React Aria reads to tell where the pointer heads.
    jest
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockImplementation(function (this: HTMLElement) {
        if (this.getAttribute('role') !== 'menu') {
          return new DOMRect();
        }
        return this === rootMenu
          ? new DOMRect(0, 0, 200, 240)
          : new DOMRect(200, 0, 200, 240);
      });
    // React Aria handles one pointer move every 50ms.
    let now = Date.now();
    jest.spyOn(Date, 'now').mockImplementation(() => (now += 100));

    await user.pointer({
      target: screen.getByRole('menuitem', {name: 'Parent'}),
      coords: {clientX: 100, clientY: 20},
    });
    expect(await screen.findByRole('menuitemradio', {name: 'Child'})).toBeInTheDocument();

    // Moving toward the submenu blocks the parent menu, so crossing a sibling
    // item on the way does not close the submenu.
    await user.pointer({coords: {clientX: 120, clientY: 30}});
    await user.pointer({coords: {clientX: 150, clientY: 50}});
    await waitFor(() => expect(rootMenu).toHaveStyle({pointerEvents: 'none'}));
    await expect(
      user.hover(screen.getByRole('menuitemradio', {name: 'Sibling'}))
    ).rejects.toThrow('pointer-events: none');
    expect(screen.getByRole('menuitemradio', {name: 'Child'})).toBeInTheDocument();

    // Moving away from the submenu unblocks the parent menu. The pointer is
    // still over the blocked menu, so skip user-event's pointer-events check.
    await userEvent
      .setup({pointerEventsCheck: 0})
      .pointer({coords: {clientX: 100, clientY: 60}});
    await waitFor(() => expect(rootMenu).not.toHaveStyle({pointerEvents: 'none'}));
  });

  it('keeps the menu open when the parent menu is clicked while blocked', async () => {
    const onAction = jest.fn();
    render(
      <DropdownMenu
        triggerLabel="Menu"
        items={[
          {
            key: 'parent',
            label: 'Parent',
            submenu: true,
            children: [{key: 'child', label: 'Child'}],
          },
          {key: 'sibling', label: 'Sibling', onAction},
        ]}
      />,
      {wrapper: ThemeWrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
    await userEvent.hover(screen.getByRole('menuitem', {name: 'Parent'}));
    expect(await screen.findByRole('menuitemradio', {name: 'Child'})).toBeInTheDocument();

    // While the pointer heads toward the submenu, React Aria sets
    // `pointer-events: none` on the parent menu, so a click aimed at a sibling
    // lands on the panel behind the menu items.
    // oxlint-disable-next-line testing-library/no-node-access
    const parentPanel = screen.getAllByRole('menu')[0]!.parentElement!;
    await userEvent.click(parentPanel, {pointerEventsCheck: 0});

    expect(onAction).not.toHaveBeenCalled();
    expect(screen.getByRole('button', {name: 'Menu'})).toHaveAttribute(
      'aria-expanded',
      'true'
    );
    expect(screen.getByRole('menuitemradio', {name: 'Child'})).toBeInTheDocument();
  });

  it.each(['Escape', 'ArrowLeft'])(
    'closes nested submenus one level at a time with %s',
    async key => {
      render(
        <DropdownMenu
          triggerLabel="Menu"
          items={[
            {
              key: 'parent',
              label: 'More actions',
              submenu: true,
              children: [
                {
                  key: 'child',
                  label: 'Nested actions',
                  submenu: true,
                  children: [{key: 'leaf', label: 'Run action'}],
                },
              ],
            },
          ]}
        />,
        {wrapper: ThemeWrapper}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
      const parent = screen.getByRole('menuitem', {name: 'More actions'});
      await waitFor(() => expect(parent).toHaveFocus());

      await userEvent.keyboard('{ArrowRight}');
      const child = await screen.findByRole('menuitem', {name: 'Nested actions'});
      await waitFor(() => expect(child).toHaveFocus());

      await userEvent.keyboard('{ArrowRight}');
      const leaf = await screen.findByRole('menuitemradio', {name: 'Run action'});
      await waitFor(() => expect(leaf).toHaveFocus());

      await userEvent.keyboard(`{${key}}`);
      expect(
        screen.queryByRole('menuitemradio', {name: 'Run action'})
      ).not.toBeInTheDocument();
      await waitFor(() => expect(child).toHaveFocus());
      expect(parent).toHaveAttribute('aria-expanded', 'true');

      await userEvent.keyboard('{ArrowRight}');
      await waitFor(() =>
        expect(screen.getByRole('menuitemradio', {name: 'Run action'})).toHaveFocus()
      );

      await userEvent.keyboard(`{${key}}`);
      expect(
        screen.queryByRole('menuitemradio', {name: 'Run action'})
      ).not.toBeInTheDocument();
      await waitFor(() => expect(child).toHaveFocus());

      await userEvent.keyboard(`{${key}}`);
      expect(
        screen.queryByRole('menuitem', {name: 'Nested actions'})
      ).not.toBeInTheDocument();
      await waitFor(() => expect(parent).toHaveFocus());
      expect(screen.getByRole('button', {name: 'Menu'})).toHaveAttribute(
        'aria-expanded',
        'true'
      );
      await userEvent.keyboard('{Escape}');
      expect(screen.queryByRole('menu')).not.toBeInTheDocument();
      await waitFor(() =>
        expect(screen.getByRole('button', {name: 'Menu'})).toHaveFocus()
      );
    }
  );

  it('keeps the root menu open when activating a submenu', async () => {
    const onAction = jest.fn();
    render(
      <DropdownMenu
        triggerLabel="Menu"
        items={[
          {
            key: 'parent',
            label: 'More actions',
            submenu: {title: 'Actions'},
            children: [{key: 'child', label: 'Run action', onAction}],
          },
        ]}
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
    await waitFor(() =>
      expect(screen.getByRole('menuitem', {name: 'More actions'})).toHaveFocus()
    );
    await userEvent.keyboard('{Enter}');

    const child = await screen.findByRole('menuitemradio', {name: 'Run action'});
    expect(screen.getByRole('button', {name: 'Menu'})).toHaveAttribute(
      'aria-expanded',
      'true'
    );
    expect(screen.getByText('Actions')).toBeInTheDocument();
    await userEvent.click(child);

    expect(onAction).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Menu'})).toHaveAttribute(
      'aria-expanded',
      'false'
    );
  });

  it('opens the submenus of a menu nested in another menu', async () => {
    const onAction = jest.fn();
    render(
      <DropdownMenu
        triggerLabel="Outer"
        items={[{key: 'outer-item', label: 'Outer item'}]}
        menuFooter={
          <DropdownMenu
            triggerLabel="Inner"
            items={[
              {
                key: 'inner-parent',
                label: 'Inner parent',
                submenu: true,
                children: [{key: 'inner-child', label: 'Inner child', onAction}],
              },
            ]}
          />
        }
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Outer'}));
    await userEvent.click(screen.getByRole('button', {name: 'Inner'}));
    await userEvent.hover(screen.getByRole('menuitem', {name: 'Inner parent'}));

    // The nested menu starts its own menu tree, so its submenu opens at the
    // first level of that tree.
    const child = await screen.findByRole('menuitemradio', {name: 'Inner child'});
    expect(screen.getByRole('menuitem', {name: 'Inner parent'})).toHaveAttribute(
      'aria-expanded',
      'true'
    );
    expect(screen.getByRole('button', {name: 'Outer'})).toHaveAttribute(
      'aria-expanded',
      'true'
    );

    await userEvent.click(child);

    // Selecting an item of the nested menu closes the outer menu too.
    expect(onAction).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Outer'})).toHaveAttribute(
      'aria-expanded',
      'false'
    );
  });

  it('renders disabled', async () => {
    const onAction = jest.fn();

    render(
      <DropdownMenu
        disabled
        items={[
          {
            key: 'item1',
            label: 'Item',
            submenu: true,
            children: [{key: 'subitem', label: 'Sub Item', onAction}],
          },
          {key: 'item2', label: 'Item Two'},
        ]}
        triggerLabel="Menu"
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Menu'}));

    // Items should not appear
    expect(screen.queryByRole('menuitemradio')).not.toBeInTheDocument();
  });

  it('closes after clicking link', async () => {
    render(
      <DropdownMenu
        items={[{key: 'item1', label: 'Item One', to: '/test'}]}
        triggerLabel="Menu"
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Item One'}));
    await waitFor(() => {
      expect(screen.queryByRole('menuitemradio')).not.toBeInTheDocument();
    });
  });

  it('closes after clicking external link', async () => {
    const onAction = jest.fn();

    render(
      <DropdownMenu
        items={[
          {
            key: 'item1',
            label: 'Item One',
            externalHref: 'https://example.com',
            onAction,
          },
        ]}
        triggerLabel="Menu"
      />,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Item One'}));
    await waitFor(() => {
      expect(screen.queryByRole('menuitemradio')).not.toBeInTheDocument();
    });
    expect(onAction).toHaveBeenCalledTimes(1);
  });

  it('navigates to link on meta key', async () => {
    const onAction = jest.fn();
    const user = userEvent.setup();

    const errorSpy = jest.spyOn(console, 'error').mockImplementation(() => {});

    render(
      <DropdownMenu
        items={[
          {key: 'item1', label: 'Item One', to: '/test'},
          {key: 'item2', label: 'Item Two', to: '/test2', onAction},
        ]}
        triggerLabel="Menu"
      />,
      {wrapper: ThemeWrapper}
    );

    await user.click(screen.getByRole('button', {name: 'Menu'}));
    await user.keyboard('{ArrowDown}');
    await user.keyboard('[MetaLeft>]'); // Press meta key without releasing
    await user.keyboard('{Enter}');
    await user.keyboard('[/MetaLeft]'); // Release meta key

    expect(onAction).toHaveBeenCalledTimes(1);
    // JSDOM throws an error on navigation to random urls. Jest 30.4.1 may
    // forward the same error twice, so the exact call count is not meaningful.
    expect(errorSpy).toHaveBeenCalled();
  });

  it('navigates to external link enter', async () => {
    const onAction = jest.fn();
    const user = userEvent.setup();

    render(
      <DropdownMenu
        items={[
          {key: 'item1', label: 'Item One', externalHref: 'https://example.com/foo'},
          {
            key: 'item2',
            label: 'Item Two',
            externalHref: 'https://example.com/bar',
            onAction,
          },
        ]}
        triggerLabel="Menu"
      />,
      {wrapper: ThemeWrapper}
    );

    await user.click(screen.getByRole('button', {name: 'Menu'}));
    await user.keyboard('{ArrowDown}');
    await user.keyboard('{Enter}');

    expect(onAction).toHaveBeenCalledTimes(1);
  });

  it('should allow opening of a nearby menu', async () => {
    // render two menus
    render(
      <Fragment>
        <DropdownMenu items={[{key: 'item1', label: 'Item One'}]} triggerLabel="Menu A" />
        <DropdownMenu items={[{key: 'item2', label: 'Item Two'}]} triggerLabel="Menu B" />
      </Fragment>,
      {wrapper: ThemeWrapper}
    );

    // Open menu A
    await userEvent.click(screen.getByRole('button', {name: 'Menu A'}));

    // Open menu B
    await userEvent.click(screen.getByRole('button', {name: 'Menu B'}));

    // Menu B should be open
    const menuB = await screen.findByRole('menuitemradio', {name: 'Item Two'});
    expect(menuB).toBeInTheDocument();
    await waitFor(() => {
      expect(menuB).toHaveFocus();
    });

    // Menu A should be closed
    expect(
      screen.queryByRole('menuitemradio', {name: 'Item One'})
    ).not.toBeInTheDocument();
  });

  describe('virtualization', () => {
    // jsdom does not lay out or scroll. Give elements a height so the menu has a
    // viewport and room to scroll, and make scrollTo move the scroll position
    // like a browser does.
    const stubs: Array<[typeof Element.prototype, string, PropertyDescriptor]> = [
      [HTMLElement.prototype, 'offsetHeight', {get: () => 100}],
      [Element.prototype, 'clientHeight', {get: () => 100}],
      [Element.prototype, 'scrollHeight', {get: () => 50_000}],
      [
        Element.prototype,
        'scrollTo',
        {
          value(this: Element, options?: ScrollToOptions) {
            this.scrollTop = options?.top ?? this.scrollTop;
            this.dispatchEvent(new Event('scroll'));
          },
        },
      ],
    ];
    const originals = stubs.map(
      ([target, name]) =>
        [target, name, Object.getOwnPropertyDescriptor(target, name)] as const
    );

    beforeEach(() => {
      for (const [target, name, descriptor] of stubs) {
        Object.defineProperty(target, name, {configurable: true, ...descriptor});
      }
    });

    afterEach(() => {
      for (const [target, name, descriptor] of originals) {
        if (descriptor) {
          Object.defineProperty(target, name, descriptor);
        } else {
          Reflect.deleteProperty(target, name);
        }
      }
    });

    const manyItems = Array.from({length: 500}, (_, index) => ({
      key: `item-${index}`,
      label: `Item ${index}`,
    }));

    function scrollMenuTo(top: number) {
      const menu = screen.getByRole('menu');
      menu.scrollTop = top;
      fireEvent.scroll(menu);
    }

    it('renders only the items near the viewport in a long menu', async () => {
      render(<DropdownMenu triggerLabel="Menu" items={manyItems} />, {
        wrapper: ThemeWrapper,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));

      const rendered = screen.getAllByRole('menuitemradio');
      expect(rendered.length).toBeGreaterThan(0);
      expect(rendered.length).toBeLessThan(manyItems.length);
      expect(screen.getByRole('menuitemradio', {name: 'Item 0'})).toBeInTheDocument();
    });

    it('tells assistive technology the position of an item in the full menu', async () => {
      render(<DropdownMenu triggerLabel="Menu" items={manyItems} />, {
        wrapper: ThemeWrapper,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));

      const item = screen.getByRole('menuitemradio', {name: 'Item 2'});
      expect(item).toHaveAttribute('aria-posinset', '3');
      expect(item).toHaveAttribute('aria-setsize', String(manyItems.length));
    });

    it('does not set positions in a menu that is not virtualized', async () => {
      render(
        <DropdownMenu
          triggerLabel="Menu"
          items={manyItems}
          virtualizeThreshold={Infinity}
        />,
        {wrapper: ThemeWrapper}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));

      expect(screen.getByRole('menuitemradio', {name: 'Item 2'})).not.toHaveAttribute(
        'aria-posinset'
      );
    });

    it('updates a mounted item when its props change', async () => {
      // Rows that did not change are not re-rendered while scrolling. A row whose
      // item changed, such as a project that was just bookmarked, must still update.
      const {rerender} = render(<DropdownMenu triggerLabel="Menu" items={manyItems} />, {
        wrapper: ThemeWrapper,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
      scrollMenuTo(10);

      rerender(
        <DropdownMenu
          triggerLabel="Menu"
          items={manyItems.map(item =>
            item.key === 'item-0' ? {...item, label: 'Item 0 (bookmarked)'} : item
          )}
        />
      );

      expect(
        screen.getByRole('menuitemradio', {name: 'Item 0 (bookmarked)'})
      ).toBeInTheDocument();
    });

    it('does not re-render mounted items when the menu scrolls', async () => {
      // Item content renders with its row, so counting calls counts row renders.
      const renderLeadingItems = jest.fn(() => null);
      render(
        <DropdownMenu
          triggerLabel="Menu"
          items={manyItems.map(item => ({...item, leadingItems: renderLeadingItems}))}
        />,
        {wrapper: ThemeWrapper}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
      const mountedCount = screen.getAllByRole('menuitemradio').length;
      renderLeadingItems.mockClear();

      scrollMenuTo(10);

      // Only rows that newly scrolled into view render, not every mounted row.
      expect(renderLeadingItems.mock.calls.length).toBeLessThan(mountedCount);
    });

    it('reaches items outside the window with the keyboard', async () => {
      render(<DropdownMenu triggerLabel="Menu" items={manyItems} />, {
        wrapper: ThemeWrapper,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
      await waitFor(() =>
        expect(screen.getByRole('menuitemradio', {name: 'Item 0'})).toHaveFocus()
      );
      expect(
        screen.queryByRole('menuitemradio', {name: 'Item 499'})
      ).not.toBeInTheDocument();

      await userEvent.keyboard('{End}');

      await waitFor(() =>
        expect(screen.getByRole('menuitemradio', {name: 'Item 499'})).toHaveFocus()
      );
    });

    it('returns to search from the first item after scrolling away', async () => {
      render(
        <DropdownMenu
          triggerLabel="Menu"
          search={{placeholder: 'Search items'}}
          items={manyItems}
        />,
        {wrapper: ThemeWrapper}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
      const search = screen.getByRole('searchbox', {name: 'Search items'});
      await waitFor(() => expect(search).toHaveFocus());

      scrollMenuTo(20_000);
      await waitFor(() =>
        expect(
          screen.queryByRole('menuitemradio', {name: 'Item 0'})
        ).not.toBeInTheDocument()
      );

      // Item 0 is not mounted, so ArrowDown scrolls it into view before
      // focusing it.
      await userEvent.keyboard('{ArrowDown}');
      await waitFor(() =>
        expect(screen.getByRole('menuitemradio', {name: 'Item 0'})).toHaveFocus()
      );
      await userEvent.keyboard('{ArrowUp}');
      expect(search).toHaveFocus();
    });

    it('keeps keyboard focus on an item scrolled out of view', async () => {
      render(<DropdownMenu triggerLabel="Menu" items={manyItems} />, {
        wrapper: ThemeWrapper,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
      await waitFor(() =>
        expect(screen.getByRole('menuitemradio', {name: 'Item 0'})).toHaveFocus()
      );
      await userEvent.keyboard('{ArrowDown}');
      expect(screen.getByRole('menuitemradio', {name: 'Item 1'})).toHaveFocus();
      // Let the virtualizer settle its scroll to Item 1 before scrolling away.
      await act(() => new Promise(resolve => requestAnimationFrame(resolve)));

      scrollMenuTo(10_000);
      await waitFor(() =>
        expect(
          screen.queryByRole('menuitemradio', {name: 'Item 2'})
        ).not.toBeInTheDocument()
      );

      // The focused item stays mounted, so focus stays in the menu and the
      // keyboard keeps working.
      expect(screen.getByRole('menuitemradio', {name: 'Item 1'})).toHaveFocus();
      await userEvent.keyboard('{ArrowDown}');
      await waitFor(() =>
        expect(screen.getByRole('menuitemradio', {name: 'Item 2'})).toHaveFocus()
      );
    });

    it('renders every item when the menu is under the threshold', async () => {
      render(
        <DropdownMenu
          triggerLabel="Menu"
          virtualizeThreshold={manyItems.length}
          items={manyItems}
        />,
        {wrapper: ThemeWrapper}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));

      expect(screen.getAllByRole('menuitemradio')).toHaveLength(manyItems.length);
    });

    it('applies the parent menu threshold to submenus', async () => {
      render(
        <DropdownMenu
          triggerLabel="Menu"
          virtualizeThreshold={manyItems.length}
          items={[{key: 'more', label: 'More', submenu: true, children: manyItems}]}
        />,
        {wrapper: ThemeWrapper}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
      await userEvent.hover(screen.getByRole('menuitem', {name: 'More'}));

      expect(
        await screen.findByRole('menuitemradio', {name: 'Item 499'})
      ).toBeInTheDocument();
      expect(screen.getAllByRole('menuitemradio')).toHaveLength(manyItems.length);
    });

    it('opens a submenu whose trigger mounts while another submenu is open', async () => {
      render(
        <DropdownMenu
          triggerLabel="Menu"
          items={[
            {
              key: 'first',
              // The longest label, which a virtualized menu keeps mounted.
              label: 'First submenu with a long label',
              submenu: true,
              children: [{key: 'first-child', label: 'First child'}],
            },
            ...manyItems,
            {
              key: 'second',
              label: 'Second submenu',
              submenu: true,
              children: [{key: 'second-child', label: 'Second child'}],
            },
          ]}
        />,
        {wrapper: ThemeWrapper}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
      const rootMenu = screen.getByRole('menu');
      expect(
        screen.queryByRole('menuitem', {name: 'Second submenu'})
      ).not.toBeInTheDocument();

      await userEvent.hover(
        screen.getByRole('menuitem', {name: 'First submenu with a long label'})
      );
      expect(
        await screen.findByRole('menuitemradio', {name: 'First child'})
      ).toBeInTheDocument();

      // Let the virtualizer settle its scroll to the hovered trigger.
      await act(() => new Promise(resolve => requestAnimationFrame(resolve)));

      // The second trigger mounts while the first submenu is still open.
      rootMenu.scrollTop = rootMenu.scrollHeight - rootMenu.clientHeight;
      fireEvent.scroll(rootMenu);
      const second = await screen.findByRole('menuitem', {name: 'Second submenu'});

      await userEvent.hover(second, {pointerEventsCheck: 0});
      expect(
        await screen.findByRole('menuitemradio', {name: 'Second child'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'First child'})
      ).not.toBeInTheDocument();
    });

    const sectionedItems = ['A', 'B'].map(section => ({
      key: `section-${section}`,
      label: `Section ${section}`,
      children: Array.from({length: 250}, (_, index) => ({
        key: `${section}-${index}`,
        label: `${section} ${index}`,
      })),
    }));

    it('renders only the items near the viewport in a menu with sections', async () => {
      render(<DropdownMenu triggerLabel="Menu" items={sectionedItems} />, {
        wrapper: ThemeWrapper,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));

      const sectionA = screen.getByRole('group', {name: 'Section A'});
      expect(
        within(sectionA).getByRole('menuitemradio', {name: 'A 0'})
      ).toBeInTheDocument();
      expect(screen.getAllByRole('menuitemradio').length).toBeLessThan(500);
      expect(screen.queryByRole('group', {name: 'Section B'})).not.toBeInTheDocument();
    });

    it('counts positions across sections', async () => {
      render(<DropdownMenu triggerLabel="Menu" items={sectionedItems} />, {
        wrapper: ThemeWrapper,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
      await userEvent.keyboard('{End}');

      const lastItem = await screen.findByRole('menuitemradio', {name: 'B 249'});
      expect(lastItem).toHaveAttribute('aria-posinset', '500');
      expect(lastItem).toHaveAttribute('aria-setsize', '500');
    });

    it('reaches items in a later section with the keyboard', async () => {
      render(<DropdownMenu triggerLabel="Menu" items={sectionedItems} />, {
        wrapper: ThemeWrapper,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
      await waitFor(() =>
        expect(screen.getByRole('menuitemradio', {name: 'A 0'})).toHaveFocus()
      );

      await userEvent.keyboard('{End}');

      await waitFor(() =>
        expect(screen.getByRole('menuitemradio', {name: 'B 249'})).toHaveFocus()
      );
      // The item renders inside its section, which keeps its heading.
      expect(
        within(screen.getByRole('group', {name: 'Section B'})).getByRole(
          'menuitemradio',
          {name: 'B 249'}
        )
      ).toBeInTheDocument();
    });

    it('keeps the item with the longest label mounted, so the menu does not widen while scrolling', async () => {
      const items = manyItems.map(item =>
        item.key === 'item-400'
          ? {...item, label: 'A much longer label than the rest'}
          : item
      );
      render(<DropdownMenu triggerLabel="Menu" items={items} />, {wrapper: ThemeWrapper});

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));

      expect(
        screen.queryByRole('menuitemradio', {name: 'Item 399'})
      ).not.toBeInTheDocument();
      expect(
        screen.getByRole('menuitemradio', {name: 'A much longer label than the rest'})
      ).toBeInTheDocument();
    });

    it('counts the items inside sections against the threshold', async () => {
      render(
        <DropdownMenu
          triggerLabel="Menu"
          virtualizeThreshold={500}
          items={sectionedItems}
        />,
        {wrapper: ThemeWrapper}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));

      expect(screen.getAllByRole('menuitemradio')).toHaveLength(500);
    });

    it('keeps virtualizing when a search leaves fewer items than the threshold', async () => {
      render(
        <DropdownMenu
          triggerLabel="Menu"
          search={{placeholder: 'Search items'}}
          items={manyItems}
        />,
        {wrapper: ThemeWrapper}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Menu'}));
      const item = screen.getByRole('menuitemradio', {name: 'Item 1'});

      // Leaves Item 1 and Item 10–19 and 100–199, which is under the threshold.
      // Rendering all 111 matches at once would be slow, so the menu still
      // mounts only the matches near the viewport.
      await userEvent.type(
        screen.getByRole('searchbox', {name: 'Search items'}),
        'Item 1'
      );

      await waitFor(() =>
        expect(
          screen.queryByRole('menuitemradio', {name: 'Item 2'})
        ).not.toBeInTheDocument()
      );
      const rendered = screen.getAllByRole('menuitemradio');
      expect(rendered.length).toBeGreaterThan(0);
      expect(rendered.length).toBeLessThan(111);
      expect(screen.getByRole('menuitemradio', {name: 'Item 1'})).toBe(item);
    });

    it.each([
      ['virtualized', undefined],
      ['regular', Infinity],
    ])(
      'keeps the separator after a section in the same row as the next item in a %s menu',
      async (_, virtualizeThreshold) => {
        render(
          <DropdownMenu
            triggerLabel="Menu"
            virtualizeThreshold={virtualizeThreshold}
            items={[
              {key: 'section', label: 'Section', children: manyItems.slice(0, 2)},
              {key: 'after', label: 'After the section'},
              ...manyItems.slice(2),
            ]}
          />,
          {wrapper: ThemeWrapper}
        );

        await userEvent.click(screen.getByRole('button', {name: 'Menu'}));

        // A row holds exactly one item. The separator above an item must be in
        // that item's row, so the two scroll and are measured together.
        const row = screen.getAllByRole('presentation').find(element => {
          const items = within(element).queryAllByRole('menuitemradio');
          return (
            items.length === 1 &&
            items[0] === screen.getByRole('menuitemradio', {name: 'After the section'}) &&
            within(element).queryByRole('separator')
          );
        });
        expect(row).toBeInTheDocument();
        // The virtualizer measures rows by data-index.
        if (virtualizeThreshold === undefined) {
          expect(row).toHaveAttribute('data-index');
        } else {
          expect(row).not.toHaveAttribute('data-index');
        }
      }
    );
  });
});

function ThemeWrapper({children}: {children: React.ReactNode}) {
  return <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>;
}
