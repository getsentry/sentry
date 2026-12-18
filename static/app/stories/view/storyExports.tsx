import React, {Fragment, useEffect, useLayoutEffect, useRef} from 'react';
import {ErrorBoundary} from '@sentry/react';
import {useQuery} from '@tanstack/react-query';
import {parseAsStringEnum, useQueryState} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';
import {Tag} from '@sentry/scraps/badge';
import {InlineCode} from '@sentry/scraps/code';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Tabs, type TabsComponents} from '@sentry/scraps/tabs';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import * as Storybook from 'sentry/stories';
import {APIReference} from 'sentry/stories/apiReference';

import {handleExpressiveCodeCopyClick} from './expressiveCodeCopy';
import {StoryFooter} from './storyFooter';
import {storyMdxComponents} from './storyMdxComponent';
import {StoryResources} from './storyResources';
import {StorySourceLinks} from './storySourceLinks';
import {StoryTableOfContents} from './storyTableOfContents';
import {
  isMDXStory,
  type MDXStoryDescriptor,
  type StoryDescriptor,
  type StoryDocumentation,
} from './useStoriesLoader';
import type {StoryExports as StoryExportValues} from './useStory';
import {StoryContextProvider, useStory} from './useStory';

type StoryTab = 'usage' | 'api' | 'resources';

export function StoryExports(props: {story: StoryDescriptor}) {
  return (
    <StoryContextProvider story={props.story}>
      <StoryLayout />
    </StoryContextProvider>
  );
}

function StoryLayout() {
  const {story} = useStory();
  const storyScrollRef = useRef<HTMLElement>(null);
  const titleRef = useRef<HTMLElement>(null);
  const [tab, setTab] = useQueryState(
    'tab',
    parseAsStringEnum<StoryTab>(['usage', 'api', 'resources'])
      .withOptions({history: 'push'})
      .withDefault('usage')
  );
  const documentation = useStoryDocumentation(
    (isMDXStory(story) ? story.exports.documentation : story.exports.documentation) as
      | StoryDocumentation
      | undefined,
    story.filename
  );

  useLayoutEffect(() => {
    const scrollport = storyScrollRef.current;
    const title = titleRef.current;
    if (!scrollport || !title) {
      return;
    }

    let titleHeight = 0;
    const updateVisibleTitleHeight = () => {
      const visibleHeight = Math.max(0, titleHeight - scrollport.scrollTop);
      scrollport.style.setProperty('--visible-story-title-height', `${visibleHeight}px`);
    };
    const measureTitle = () => {
      titleHeight = title.offsetHeight;
      updateVisibleTitleHeight();
    };
    const observer = new ResizeObserver(measureTitle);
    observer.observe(title);
    measureTitle();
    scrollport.addEventListener('scroll', updateVisibleTitleHeight, {passive: true});

    return () => {
      observer.disconnect();
      scrollport.removeEventListener('scroll', updateVisibleTitleHeight);
    };
  }, []);

  return (
    <Container minHeight="0">
      {tabLayoutProps => (
        <Tabs
          aria-label={t('Component documentation')}
          {...tabLayoutProps}
          value={tab}
          onChange={setTab}
        >
          {({TabList, TabPanels}) => (
            <Container
              ref={storyScrollRef}
              as="main"
              containerType="size"
              flexGrow={1}
              minHeight="0"
              overflowY="auto"
              onClick={handleExpressiveCodeCopyClick}
            >
              <Grid
                areas='"title title" "story contents"'
                columns="minmax(0, 1fr) auto"
                rows="auto 1fr"
                minHeight="100%"
              >
                {isMDXStory(story) ? (
                  <MDXStoryTitle ref={titleRef} story={story} TabList={TabList} />
                ) : null}
                <Stack
                  area="story"
                  width="100%"
                  minWidth="0px"
                  maxWidth={{zero: '580px', '3xl': '832px'}}
                  gap="3xl"
                  padding={isMDXStory(story) ? 'xl xl 3xl' : '0 xl 3xl'}
                  margin={{zero: '0', '3xl': '0 auto'}}
                >
                  <Stack flexGrow={1} minWidth="0px">
                    <StoryTabPanels documentation={documentation} TabPanels={TabPanels} />
                  </Stack>
                  <ErrorBoundary>
                    <StorySourceLinks />
                  </ErrorBoundary>
                  <StoryFooter />
                </Stack>
                <StoryTableOfContents />
              </Grid>
            </Container>
          )}
        </Tabs>
      )}
    </Container>
  );
}

function makeStorybookDocumentTitle(title: string | undefined): string {
  return title ? `${title} — Scraps` : 'Scraps';
}

function MDXStoryTitle({
  TabList,
  ref,
  story,
}: {
  TabList: TabsComponents<StoryTab>['TabList'];
  ref: React.Ref<HTMLElement>;
  story: MDXStoryDescriptor;
}) {
  const frontmatter = story.exports.frontmatter;
  const title = frontmatter?.title;
  const description = frontmatter?.description;

  useEffect(() => {
    document.title = makeStorybookDocumentTitle(title);
  }, [title]);

  return (
    <Grid
      ref={ref}
      as="header"
      area="title"
      columns="subgrid"
      background="secondary"
      padding="3xl 0 0 0"
      borderBottomColor="primary"
    >
      <Stack
        width="100%"
        minWidth="0px"
        maxWidth={{zero: '580px', '3xl': '832px'}}
        gap="2xl"
        padding="0 xl"
        margin={{zero: '0', '3xl': '0 auto'}}
      >
        <Stack
          gap="xl"
          padding={frontmatter?.layout === 'document' ? '0 0 2xl 0' : undefined}
        >
          <Flex direction="row" gap="sm" align="center">
            <Heading as="h1">{title}</Heading>
            {frontmatter?.status ? (
              frontmatter.status === 'stable' ? null : (
                <Tag
                  variant={frontmatter.status === 'in-progress' ? 'warning' : 'promotion'}
                >
                  {frontmatter.status === 'in-progress' ? 'In Progress' : 'Experimental'}
                </Tag>
              )
            ) : null}
          </Flex>
          {description && (
            <Text as="p" density="comfortable">
              {description}
            </Text>
          )}
        </Stack>

        <StoryTabList TabList={TabList} />
      </Stack>
    </Grid>
  );
}

function StoryTabList({TabList}: {TabList: TabsComponents<StoryTab>['TabList']}) {
  const {story} = useStory();

  if (!isMDXStory(story)) {
    return null;
  }
  if (story.exports.frontmatter?.layout === 'document') {
    return null;
  }

  return (
    <TabList>
      <TabList.Item key="usage">{t('Usage')}</TabList.Item>
      {story.exports.documentation ? (
        <TabList.Item key="api">{t('API')}</TabList.Item>
      ) : null}

      {isMDXStory(story) && story.exports.frontmatter?.resources ? (
        <TabList.Item key="resources">{t('Resources')}</TabList.Item>
      ) : null}
    </TabList>
  );
}

function StoryTabPanels({
  TabPanels,
  ...props
}: {
  TabPanels: TabsComponents<StoryTab>['TabPanels'];
  documentation: TypeLoader.TypeLoaderResult | undefined;
}) {
  const {story} = useStory();

  if (!isMDXStory(story)) {
    return (
      <Fragment>
        <StoryUsage />
        {props.documentation && <StoryAPI documentation={props.documentation} />}
      </Fragment>
    );
  }

  // A document is just a single page
  if (story.exports.frontmatter?.layout === 'document') {
    return <StoryUsage />;
  }

  return (
    <Container flexGrow={1} minWidth="0">
      {layoutProps => (
        <TabPanels {...layoutProps}>
          <TabPanels.Item key="usage">
            <StoryModuleExports exports={props.documentation?.exports} />
            <StoryUsage />
          </TabPanels.Item>
          <TabPanels.Item key="api">
            <StoryAPI documentation={props.documentation} />
          </TabPanels.Item>
          <TabPanels.Item key="resources">
            <StoryResources />
          </TabPanels.Item>
        </TabPanels>
      )}
    </Container>
  );
}
const EXPECTED_EXPORTS = new Set<keyof StoryExportValues>([
  'frontmatter',
  'documentation',
]);

function StoryUsage() {
  const {
    story: {
      exports: {default: Story, ...namedExports},
      filename,
    },
  } = useStory();

  return (
    <Fragment>
      {Story && (
        <Storybook.Section flexGrow={1}>
          <ErrorBoundary
            fallback={
              <Alert variant="danger" showIcon={false}>
                Problem loading <InlineCode>{filename}</InlineCode>
              </Alert>
            }
          >
            <Story components={storyMdxComponents} />
          </ErrorBoundary>
        </Storybook.Section>
      )}
      {Object.entries(namedExports).map(([name, MaybeComponent]) => {
        if (filename.endsWith('.mdx')) {
          return null;
        }
        if (EXPECTED_EXPORTS.has(name as keyof StoryExportValues)) {
          return null;
        }
        if (typeof MaybeComponent === 'function') {
          const Component = MaybeComponent as React.ComponentType;
          return (
            <Storybook.Section key={name}>
              <Component />
            </Storybook.Section>
          );
        }
        // eslint-disable-next-line no-console
        console.error(
          `Story exported an unsupported key ${name} with value: ${typeof MaybeComponent}`
        );
        return null;
      })}
    </Fragment>
  );
}

function StoryAPI(props: {documentation: TypeLoader.TypeLoaderResult | undefined}) {
  if (!props.documentation || !('props' in props.documentation)) {
    return null;
  }

  return (
    <Fragment>
      {Object.entries(props.documentation.props ?? {}).map(([key, value]) => {
        return <APIReference key={key} componentProps={value} />;
      })}
    </Fragment>
  );
}

/**
 * Documentation modules are lazy-compiled in development mode so we have to fetch them.
 */
function useStoryDocumentation(
  documentation: StoryDocumentation | undefined,
  storyFilename: string
): TypeLoader.TypeLoaderResult | undefined {
  const query = useQuery({
    queryKey: ['stories-documentation', storyFilename, documentation],
    queryFn: async () => {
      if (!documentation) {
        throw new Error('Missing documentation');
      }
      const result = await documentation;
      if (result && 'default' in result) {
        return result.default;
      }
      return result;
    },
    enabled: !!documentation,
    staleTime: 60_000,
  });

  return query.data;
}

function StoryModuleExports(props: {
  exports: TypeLoader.TypeLoaderResult['exports'] | undefined;
}) {
  if (!props.exports) {
    return null;
  }
  return <Storybook.ModuleExports exports={props.exports} />;
}
