import {type PropsWithChildren, useEffect, useState} from 'react';
import {useLocation} from 'react-router';
import {css, Global, useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {useQueryState} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';
import {GlobalDrawer} from '@sentry/scraps/drawer';
import {Container, Grid, Stack, useResponsivePropValue} from '@sentry/scraps/layout';
import {TrackingContextProvider} from '@sentry/scraps/trackingContext';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {OrganizationContainer} from 'sentry/views/organizationContainer';
import {RouteAnalyticsContextProvider} from 'sentry/views/routeAnalyticsContextProvider';

import {StoryLanding} from './landing';
import {StoryExports} from './storyExports';
import {StoryHeader} from './storyHeader';
import {StorySidebar} from './storySidebar';
import {StoryTreeNode, useFlatStoryList, type StoryCategory} from './storyTree';
import {useStoryDarkModeTheme} from './useStoriesDarkMode';
import {useStoriesLoader} from './useStoriesLoader';
import {useStoryParams} from './useStoryParams';

export default function Stories() {
  const location = useLocation();
  const [name] = useQueryState('name');
  return isLandingPage(location) && !name ? <StoriesLanding /> : <StoryDetail />;
}

function StoriesLanding() {
  return (
    <StoriesLayout>
      <StoryMainContainer
        as="main"
        area="main"
        containerType="inline-size"
        gap="xl"
        overflowY="auto"
        paddingBottom="3xl"
        edgeGutter="0"
        // Let the hero's background run under the iOS notch. The sidebar covers the left side.
        style={{
          marginLeft: 'calc(-1 * var(--safe-area-left, 0px))',
          marginRight: 'calc(-1 * var(--safe-area-right, 0px))',
        }}
      >
        <StoryLanding />
      </StoryMainContainer>
    </StoriesLayout>
  );
}

function StoryDetail() {
  const [name] = useQueryState('name');
  const {storyCategory, storySlug} = useStoryParams();
  const stories = useFlatStoryList();

  let storyNode = getStoryFromParams(stories, {category: storyCategory, slug: storySlug});

  // If we don't have a story node, try to find it by the filesystem path
  if (!storyNode && name) {
    const nodes = Object.values(stories).flat();
    const queue = [...nodes];

    while (queue.length > 0) {
      const node = queue.pop();
      if (!node) {
        break;
      }

      if (node.filesystemPath === name) {
        storyNode = node;
        break;
      }

      for (const key in node.children) {
        queue.push(node.children[key]!);
      }
    }
  }

  const story = useStoriesLoader({files: storyNode ? [storyNode.filesystemPath] : []});

  return (
    <StoriesLayout>
      {story.isLoading ? (
        <Container as="main" area="main" padding="xl" overflowY="auto">
          <LoadingIndicator />
        </Container>
      ) : story.isError ? (
        <Container as="main" area="main" padding="xl" overflowY="auto">
          <Alert.Container>
            <Alert variant="danger">
              <strong>{story.error.name}:</strong> {story.error.message}
            </Alert>
          </Alert.Container>
        </Container>
      ) : story.isSuccess ? (
        <StoryMainContainer area="main" containerType="inline-size" minHeight="0">
          {story.data.map(s => (
            <StoryExports key={s.filename} story={s} />
          ))}
        </StoryMainContainer>
      ) : (
        <Container as="main" area="main" padding="xl" overflowY="auto">
          <strong>The file you selected does not export a story.</strong>
        </Container>
      )}
    </StoriesLayout>
  );
}

function useStoriesFavicon() {
  useEffect(() => {
    const faviconNode = document.querySelector<HTMLLinkElement>(
      'link[rel="icon"][type="image/png"]'
    );
    if (!faviconNode) {
      return () => {};
    }

    const originalHref = faviconNode.href;
    const url = new URL(originalHref);
    const storiesFaviconPath = `${url.origin}${url.pathname.replace(/\/[^/]+$/, '/favicon-stories.png')}`;

    const applyStoriesFavicon = () => {
      if (faviconNode.href !== storiesFaviconPath) {
        faviconNode.href = storiesFaviconPath;
      }
    };

    applyStoriesFavicon();

    const observer = new MutationObserver(mutations => {
      for (const mutation of mutations) {
        if (mutation.type === 'attributes' && mutation.attributeName === 'href') {
          applyStoriesFavicon();
        }
      }
    });

    observer.observe(faviconNode, {attributes: true, attributeFilter: ['href']});

    return () => {
      observer.disconnect();
      faviconNode.href = originalHref;
    };
  }, []);
}

const storiesTracking: React.ComponentProps<
  typeof TrackingContextProvider
>['value'] = props => {
  // eslint-disable-next-line no-console
  console.log('analyticsEvent', props);
};

function StoriesLayout(props: PropsWithChildren) {
  useStoriesFavicon();
  const location = useLocation();
  // The mobile sidebar is tied to the location it was opened on, so any navigation closes it.
  const [sidebarOpenedAt, setSidebarOpenedAt] = useState<string | null>(null);
  const isSidebarOpen = sidebarOpenedAt === location.key;
  const toggleSidebar = () => setSidebarOpenedAt(isSidebarOpen ? null : location.key);

  return (
    <TrackingContextProvider value={storiesTracking}>
      <RouteAnalyticsContextProvider>
        <GlobalDrawer>
          <OrganizationContainer>
            <Container containerType="inline-size" inset="0" position="absolute">
              <Layout
                areas={{zero: '"header" "main"', xl: '"header header" "sidebar main"'}}
                background="primary"
                columns={{
                  zero: 'minmax(0, 1fr)',
                  xl: `${SIDEBAR_WIDTH.xl} minmax(0, 1fr)`,
                }}
                height="100%"
                rows="auto minmax(0, 1fr)"
              >
                <GlobalStoryStyles />
                <HeaderContainer>
                  <StoryHeader
                    isSidebarOpen={isSidebarOpen}
                    onToggleSidebar={toggleSidebar}
                  />
                </HeaderContainer>
                <StorySidebar isOpen={isSidebarOpen} />
                {props.children}
              </Layout>
            </Container>
          </OrganizationContainer>
        </GlobalDrawer>
      </RouteAnalyticsContextProvider>
    </TrackingContextProvider>
  );
}

function isLandingPage(location: ReturnType<typeof useLocation>) {
  // Handles both /scraps and /organizations/{org}/scraps
  return /\/scraps\/?$/.test(location.pathname);
}

function getStoryFromParams(
  stories: ReturnType<typeof useFlatStoryList>,
  context: {category?: StoryCategory; slug?: string}
): StoryTreeNode | undefined {
  if (stories.length === 0) {
    return undefined;
  }

  const queue = [...stories];

  while (queue.length > 0) {
    const node = queue.pop();
    if (!node) {
      break;
    }

    if (node.category === context.category && node.slug === context.slug) {
      return node;
    }

    for (const key in node.children) {
      queue.push(node.children[key]!);
    }
  }

  return undefined;
}

const SIDEBAR_WIDTH = {zero: '0px', xl: '256px'} as const;

function GlobalStoryStyles() {
  const theme = useTheme();
  const darkTheme = useStoryDarkModeTheme();
  const location = useLocation();
  const isIndex = isLandingPage(location);
  const sidebarWidth = useResponsivePropValue(SIDEBAR_WIDTH);
  // oxlint-disable-next-line react/todo
  const styles = css`
    /* match body background with header story styles */
    body {
      background-color: ${
        isIndex ? darkTheme.tokens.background.secondary : theme.tokens.background.primary
      };
    }
    /* fixed position color block to match overscroll color to story background */
    body::after {
      content: '';
      display: block;
      position: fixed;
      inset: 0;
      top: unset;
      background-color: ${theme.tokens.background.primary};
      height: 50vh;
      z-index: -1;
      pointer-events: none;
    }
    /* adjust position of global .messages-container element */
    .messages-container {
      margin-top: 52px;
      z-index: ${theme.zIndex.header};
      margin-left: ${sidebarWidth};
      background: ${theme.tokens.background.primary};
    }
  `;
  return <Global styles={styles} />;
}

const Layout = styled(Grid)`
  --stories-grid-space: 0;
  padding-left: var(--safe-area-left, 0px);
  padding-right: var(--safe-area-right, 0px);
`;

const HeaderContainer = styled('header')`
  grid-area: header;
  z-index: ${p => p.theme.zIndex.header};
  background: ${p => p.theme.tokens.background.primary};
  /* Run the header under the iOS notch. Its edgeGutter keeps the content clear. */
  margin-left: calc(-1 * var(--safe-area-left, 0px));
  margin-right: calc(-1 * var(--safe-area-right, 0px));
`;

const StoryMainContainer = styled(Stack)`
  color: ${p => p.theme.tokens.content.primary};

  h1,
  h2,
  h3,
  h4,
  h5,
  h6 {
    scroll-margin-top: ${p => p.theme.space.xl};
  }

  div + .expressive-code .frame {
    border-radius: 0 0 ${p => p.theme.radius.md} ${p => p.theme.radius.md};
    pre {
      border-radius: 0 0 ${p => p.theme.radius.md} ${p => p.theme.radius.md};
    }
  }

  .expressive-code .frame {
    margin: 0;
    box-shadow: none;
    border: none;
    pre {
      background: hsla(254, 18%, 15%, 1);
      border: 0;
    }
  }
`;
