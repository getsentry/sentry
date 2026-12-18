import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {Container, Flex} from '@sentry/scraps/layout';

import {getInboxFilterMenuItems} from './inboxFilters';

describe('InboxFilterMenu', () => {
  it.snapshot(
    'filter options',
    () => {
      const items = getInboxFilterMenuItems({
        filters: {
          archived: false,
          status: 'all',
          recipient: ['user'],
          subjectType: ['notebook'],
          eventType: ['issue.user_assigned', 'notebook.completed'],
        },
        setFilters: () => Promise.resolve(new URLSearchParams()),
      });

      // Submenus use a portal. Render the longest one alongside the main menu for SSR.
      const notificationType = items.find(item => item.key === 'type');
      return (
        <Flex padding="lg" gap="md">
          <Container position="relative" width="200px" height="280px">
            <DropdownMenu
              isOpen
              size="sm"
              minMenuWidth={200}
              triggerLabel="Filters"
              items={items}
            />
          </Container>
          {notificationType?.children && typeof notificationType.submenu === 'object' && (
            <Container position="relative" width="200px">
              <DropdownMenu
                isOpen
                size="sm"
                selectionMode={notificationType.submenu.selectionMode}
                triggerLabel={notificationType.label}
                items={notificationType.children}
              />
            </Container>
          )}
        </Flex>
      );
    },
    {tags: {area: 'core', menu: 'inbox'}}
  );
});
