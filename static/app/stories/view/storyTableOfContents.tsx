import {Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {useLocation} from 'react-router';
import {css} from '@emotion/react';
import styled from '@emotion/styled';

import {Container, Stack, useResponsivePropValue} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

type Entry = {ref: HTMLElement; title: string};

function toAlphaNumeric(str: string): string {
  return str.replace(/[^a-zA-Z0-9]/g, '').toLowerCase();
}

function getContentEntries(main: HTMLElement): Entry[] {
  const titles = Array.from(main.querySelectorAll('h2, h3, h4, h5, h6')).filter(
    title => title.closest('[data-storybook-demo]') === null
  );
  const entries: Entry[] = [];

  for (const entry of Array.from(titles ?? [])) {
    // Ensure each title has an id we can link to
    if (!entry.id) {
      entry.id = toAlphaNumeric(entry.textContent ?? '');
    }
    entries.push({title: entry.textContent ?? '', ref: entry as HTMLElement});
  }

  return entries;
}

function useStoryIndex(): Entry[] {
  const [entries, setEntries] = useState<Entry[]>([]);
  const location = useLocation();

  const hash = useMemo(() => location.hash.slice(1), [location.hash]);
  const scrolled = useRef('');

  // automatically scroll to hash
  useEffect(() => {
    if (hash) {
      // Key on the pathname too: different stories share fragments like
      // `#usage`, so the hash alone can't tell us we already scrolled here.
      const scrollKey = `${location.pathname}#${hash}`;
      const entry = entries.find(e => encodeURIComponent(e.ref.id) === hash);
      if (entry && scrollKey !== scrolled.current) {
        entry.ref.scrollIntoView();
        scrolled.current = scrollKey;
      }
    } else {
      scrolled.current = '';
    }
  }, [hash, entries, location.pathname]);

  // populate entries
  useLayoutEffect(() => {
    const main = document.querySelector('main');
    if (main) {
      const initialEntries = getContentEntries(main);
      // oxlint-disable-next-line react/set-state-in-effect
      setEntries(initialEntries);
    }
  }, []);

  // update entries when content changes
  useLayoutEffect(() => {
    const observer = new MutationObserver(_mutations => {
      const main = document.querySelector('main');
      if (main) {
        const newEntries = getContentEntries(main);
        setEntries(newEntries);
      }
    });

    const main = document.querySelector('main');

    if (main) {
      observer.observe(document.body, {childList: true, subtree: true});
    }

    return () => observer.disconnect();
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [hash]);

  return entries;
}

function useActiveSection(entries: Entry[]): [string, (id: string) => void] {
  const [activeId, setActiveId] = useState('');

  useLayoutEffect(() => {
    if (entries.length === 0) {
      return void 0;
    }

    const observer = new IntersectionObserver(
      intersectionEntries => {
        intersectionEntries
          .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)
          .find(entry => {
            if (entry.isIntersecting) {
              setActiveId(entry.target.id);
              return true;
            }
            return false;
          });
      },
      {root: entries[0]?.ref.closest('main'), rootMargin: '0px 0px -35% 0px'}
    );

    entries.forEach(entry => observer.observe(entry.ref));

    return () => observer.disconnect();
  }, [entries]);

  return [activeId, setActiveId];
}

type NestedEntry = {children: NestedEntry[]; entry: Entry};

const TAGNAME_ORDER = ['H6', 'H5', 'H4', 'H3', 'H2'];

function nestContentEntries(entries: Entry[]): NestedEntry[] {
  const nestedEntries: NestedEntry[] = [];

  if (entries.length <= 1) {
    return nestedEntries;
  }

  let parentEntry: NestedEntry | null = null;
  for (let i = 0; i < entries.length; i++) {
    const previousEntry = entries[i - 1];

    if (!previousEntry) {
      nestedEntries.push({entry: entries[i]!, children: []});
      parentEntry = nestedEntries[nestedEntries.length - 1] ?? null;
      continue;
    }

    const entry = entries[i]!;
    const position = entry.ref.compareDocumentPosition(previousEntry.ref);

    const isAfter = !!(position & Node.DOCUMENT_POSITION_PRECEDING);
    const shouldNest =
      entry.ref.tagName === entries.at(0)?.ref.tagName
        ? false
        : TAGNAME_ORDER.indexOf(entry.ref.tagName) <=
          TAGNAME_ORDER.indexOf(entries[i - 1]?.ref.tagName ?? '');

    if (isAfter && shouldNest && parentEntry) {
      const parent: NestedEntry = {entry, children: []};
      parentEntry.children.push(parent);
      continue;
    }

    nestedEntries.push({entry, children: []});
    parentEntry = nestedEntries[nestedEntries.length - 1] ?? null;
  }

  return nestedEntries;
}

const STORY_INDEX_DISPLAY = {zero: 'none', '3xl': 'block'} as const;

export function StoryTableOfContents() {
  const entries = useStoryIndex();
  const nestedEntries = useMemo(() => nestContentEntries(entries), [entries]);
  const [activeId, setActiveId] = useActiveSection(entries);
  const hasEntries = nestedEntries.length > 0;
  const visibleActiveId =
    useResponsivePropValue(STORY_INDEX_DISPLAY) === 'block' ? activeId : '';

  return (
    <Container
      as={hasEntries ? 'nav' : 'div'}
      aria-label={hasEntries ? 'On this page' : undefined}
      area="contents"
      alignSelf="start"
      display={STORY_INDEX_DISPLAY}
      width="256px"
      position="sticky"
      top="0"
      maxHeight="calc(100cqh - var(--visible-story-title-height, 0px))"
      overflowY="auto"
      overscrollBehavior="contain"
      padding="xl"
    >
      {hasEntries && (
        <Fragment>
          <StoryIndexTitle>On this page</StoryIndexTitle>
          <StoryIndexList>
            {nestedEntries.map(entry => (
              <StoryContentsList
                key={entry.entry.ref.id}
                entry={entry}
                activeId={visibleActiveId}
                setActiveId={setActiveId}
              />
            ))}
          </StoryIndexList>
        </Fragment>
      )}
    </Container>
  );
}

function revealActiveLink(link: HTMLAnchorElement | null) {
  link?.scrollIntoView({block: 'nearest', inline: 'nearest'});
}

function StoryContentsList({
  entry,
  activeId,
  setActiveId,
  isChild = false,
}: {
  activeId: string;
  entry: NestedEntry;
  setActiveId: (id: string) => void;
  isChild?: boolean;
}) {
  // Check if any children are active
  const hasActiveChild = entry.children.some(
    child =>
      child.entry.ref.id === activeId ||
      child.children.some(grandChild => grandChild.entry.ref.id === activeId)
  );

  const LinkComponent = isChild ? StyledChildLink : StyledLink;
  const isActive = entry.entry.ref.id === activeId;

  return (
    <Stack as="li">
      <LinkComponent
        ref={isActive ? revealActiveLink : undefined}
        href={`#${entry.entry.ref.id}`}
        aria-current={isActive ? 'location' : undefined}
        isActive={isActive}
        hasActiveChild={hasActiveChild}
        onClick={() => setActiveId(entry.entry.ref.id)}
      >
        <Text
          ellipsis
          variant={hasActiveChild ? 'primary' : isActive ? 'accent' : 'muted'}
        >
          {entry.entry.title}
        </Text>
      </LinkComponent>
      {entry.children.length > 0 && (
        <StoryIndexList>
          {entry.children.map(child => (
            <StoryContentsList
              key={child.entry.ref.id}
              entry={child}
              activeId={activeId}
              setActiveId={setActiveId}
              isChild
            />
          ))}
        </StoryIndexList>
      )}
    </Stack>
  );
}

const StoryIndexTitle = styled('div')`
  line-height: 1.25;
  font-size: ${p => p.theme.font.size.md};
  font-weight: ${p => p.theme.font.weight.sans.regular};
  color: ${p => p.theme.tokens.content.primary};
  height: 28px;
  display: flex;
  align-items: center;
`;

const StoryIndexList = styled('ul')`
  list-style: none;
  padding-left: ${p => p.theme.space.md};
  padding-right: ${p => p.theme.space.md};
  border-left: 1px solid ${p => p.theme.tokens.border.primary};
  margin: 0;
  margin-left: -${p => p.theme.space.xl};
  display: flex;
  flex-direction: column;

  ul {
    margin-left: -${p => p.theme.space.md};
    padding-left: ${p => p.theme.space.md};
    border-left: none;
  }
`;

const StyledLink = styled('a')<{hasActiveChild: boolean; isActive: boolean}>`
  display: block;
  text-decoration: none;
  padding: ${p => p.theme.space.md};
  transition: color 80ms ease-out;
  border-radius: ${p => p.theme.radius.md};
  position: relative;

  &:hover {
    background: ${p => p.theme.tokens.interactive.transparent.neutral.background.hover};
    color: ${p => p.theme.tokens.interactive.link.neutral.hover};
  }

  ${p =>
    p.isActive &&
    css`
      &::before {
        content: '';
        display: block;
        position: absolute;
        left: -${p.theme.space.md};
        width: 4px;
        height: 16px;
        border-radius: ${p.theme.radius.xs};
        transform: translateX(-2px);
        background: ${p.theme.tokens.graphics.accent.vibrant};
      }
    `}
`;

const StyledChildLink = styled(StyledLink)<{isActive: boolean}>`
  margin-left: ${p => p.theme.space.xl};
  border-left: 0;
`;
