import styled from '@emotion/styled';

import {Stack} from '@sentry/scraps/layout';

import {CategorizedStoryTree} from './storyTree';

export const STORY_SIDEBAR_ID = 'story-sidebar';

export function StorySidebar(props: {isOpen: boolean}) {
  return (
    <SidebarContainer
      // remount on open so the hidden mobile sidebar scrolls to the current story
      key={props.isOpen ? 'open' : 'closed'}
      ref={scrollIntoView}
      as="nav"
      id={STORY_SIDEBAR_ID}
      area={{zero: 'main', xl: 'sidebar'}}
      display={{zero: props.isOpen ? 'flex' : 'none', xl: 'flex'}}
      gap="xl"
      minHeight="0"
      overflowY="auto"
      background="primary"
    >
      <CategorizedStoryTree />
    </SidebarContainer>
  );
}

function scrollIntoView(node: HTMLElement | null) {
  node
    ?.querySelector('[aria-current="page"]')
    ?.scrollIntoView({behavior: 'instant', block: 'nearest'});
}

const SidebarContainer = styled(Stack)`
  /* cover z-indexed story content on small screens, but stay below the header and overlays */
  z-index: ${p => p.theme.zIndex.header - 1};
  /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
  box-shadow: 1px 0 0 0 ${p => p.theme.tokens.border.primary};
  ul,
  li {
    list-style: none;
  }
  > ul {
    padding-left: ${p => p.theme.space.md};
    padding-block: ${p => p.theme.space.xl};
  }
  > ul > li::before {
    display: block;
    content: '';
    height: 1px;
    /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
    background: ${p => p.theme.tokens.border.secondary};
    margin: ${p => p.theme.space.xl} ${p => p.theme.space.md};
  }
  > ul > li:first-child::before {
    content: none;
  }
  h3 {
    color: ${p => p.theme.tokens.content.primary};
    font-size: ${p => p.theme.font.size.md};
    font-weight: ${p => p.theme.font.weight.sans.medium};
    margin: 0;
    padding: ${p => p.theme.space.md};
  }
`;
