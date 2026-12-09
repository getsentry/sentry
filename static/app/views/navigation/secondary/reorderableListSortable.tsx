import {useEffect, useState, type ReactNode} from 'react';
import {
  closestCenter,
  DndContext,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
} from '@dnd-kit/core';
import {restrictToParentElement, restrictToVerticalAxis} from '@dnd-kit/modifiers';
import {
  arrayMove,
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from '@dnd-kit/sortable';
import {CSS} from '@dnd-kit/utilities';

import {useScrollLock} from '@sentry/scraps/useScrollLock';

import {
  ReorderableItemContext,
  ReorderableListItemContainer,
  SecondaryNavigation,
  type SecondaryNavigationReorderableListProps,
} from './components';

/**
 * A custom PointerSensor that only activates for mouse and pen pointer events,
 * not touch events. This ensures that touch navigation (tapping) works normally.
 */
class NavigationPointerSensor extends PointerSensor {
  static activators = [
    {
      eventName: 'onPointerDown' as const,
      handler: ({nativeEvent: event}: React.PointerEvent): boolean => {
        if (!event.isPrimary || event.button !== 0 || event.pointerType === 'touch') {
          return false;
        }
        return true;
      },
    },
  ];
}

interface ReorderableListItemProps<T extends {id: string | number}> {
  children: ReactNode;
  item: T;
}

function ReorderableListItem<T extends {id: string | number}>(
  props: ReorderableListItemProps<T>
) {
  const {
    attributes,
    listeners,
    setNodeRef,
    setActivatorNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({id: props.item.id});

  return (
    <ReorderableItemContext
      value={{attributes, isDragging, listeners, setActivatorNodeRef}}
    >
      <ReorderableListItemContainer
        ref={setNodeRef}
        isDragging={isDragging}
        style={{
          transform: CSS.Transform.toString(transform),
          transition: transition ?? undefined,
        }}
      >
        {props.children}
      </ReorderableListItemContainer>
    </ReorderableItemContext>
  );
}

interface SortableReorderableListProps<
  T extends {id: string | number},
> extends SecondaryNavigationReorderableListProps<T> {
  listRef: React.Ref<HTMLUListElement>;
}

/**
 * The drag and drop half of `SecondaryNavigation.ReorderableList`, loaded the
 * first time a reorderable list is hovered or focused.
 */
export function SortableReorderableList<T extends {id: string | number}>(
  props: SortableReorderableListProps<T>
) {
  const sensors = useSensors(
    useSensor(NavigationPointerSensor, {activationConstraint: {distance: 5}}),
    useSensor(KeyboardSensor, {coordinateGetter: sortableKeyboardCoordinates})
  );

  // We need to hold a copy of the local state because dnd-kit does not play well
  // with the optimistic updates and async state.
  // See: https://github.com/clauderic/dnd-kit/issues/921
  const [items, setItems] = useState(props.items);
  useEffect(() => {
    // eslint-disable-next-line react-you-might-not-need-an-effect/no-derived-state, react/set-state-in-effect
    setItems(props.items);
  }, [props.items]);

  // During a keyboard-driven drag, lock page scroll so ArrowUp/Down don't
  // scroll the sidebar behind the dragged item.
  const scrollLock = useScrollLock(document.body);

  function handleDragEnd(event: DragEndEvent) {
    scrollLock.release();
    const {active, over} = event;
    if (over && active.id !== over.id) {
      const oldIndex = items.findIndex(item => item.id === active.id);
      const newIndex = items.findIndex(item => item.id === over.id);
      const newItems = arrayMove(items, oldIndex, newIndex);
      props.onDragEnd(newItems);
      setItems(newItems);
    }
  }

  return (
    <DndContext
      // dnd-kit renders its position: fixed live region inline by default. While the
      // panel animates, its transform turns that region into an absolute element
      // below the scrolled list. If the list overflows, the page grows a scrollbar
      // and the main content shifts.
      accessibility={{container: document.body}}
      sensors={sensors}
      collisionDetection={closestCenter}
      modifiers={[restrictToVerticalAxis, restrictToParentElement]}
      onDragStart={() => scrollLock.acquire()}
      onDragEnd={handleDragEnd}
      onDragCancel={() => scrollLock.release()}
    >
      <SortableContext items={items} strategy={verticalListSortingStrategy}>
        <SecondaryNavigation.List ref={props.listRef}>
          {items.map(item => (
            <ReorderableListItem key={item.id} item={item}>
              {props.children(item)}
            </ReorderableListItem>
          ))}
        </SecondaryNavigation.List>
      </SortableContext>
    </DndContext>
  );
}
