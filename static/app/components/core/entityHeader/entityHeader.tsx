import {useTheme} from '@emotion/react';

import {Container, Flex, Grid, Stack, useHasContainerQuery} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import type {ContainerBreakpointSize} from '@sentry/scraps/theme';

import {Placeholder} from 'sentry/components/placeholder';

import type {
  EntityHeaderMetadataItemProps,
  ResolvedMetadataItem,
} from './items/entityHeaderMetadataItem';
import {
  EntityHeaderMetadataItem,
  EntityHeaderMetadataItemSkeleton,
  MetadataDivider,
  resolveMetadataItem,
} from './items/entityHeaderMetadataItem';
import type {EntityHeaderPeopleProps} from './items/entityHeaderPeople';
import {EntityHeaderPeople} from './items/entityHeaderPeople';
import type {EntityHeaderStatProps} from './items/entityHeaderStat';
import {EntityHeaderStat} from './items/entityHeaderStat';
import type {EntityHeaderTitleProps} from './items/entityHeaderTitle';
import {EntityHeaderTitle} from './items/entityHeaderTitle';
import {CONTEXT_ROW_HEIGHT, CONTEXT_TEXT_HEIGHT, ROW_HEIGHT} from './constants';

type EntityHeaderMaxWidth = Exclude<ContainerBreakpointSize, 'zero'>;

export interface EntityHeaderProps {
  /**
   * The entity this page is about.
   */
  title: EntityHeaderTitleProps;
  /**
   * Renders every slot as a correctly sized skeleton.
   */
  isLoading?: boolean;
  /**
   * Caps the content to a size on the container scale and centers it, so the
   * header lines up with a body column of the same width. The band's
   * background and border still span the page.
   *
   * Takes a container-scale token from `'3xs'` (320px) to `'5xl'` (1280px).
   * Leave it out to keep the content full width.
   */
  maxWidth?: EntityHeaderMaxWidth;
  /**
   * Supporting facts, rendered as a wrapping row beneath the title.
   *
   * The row is a list, and `label` names it — "Replay properties". Without it a
   * screen reader meets a run of unrelated strings with nothing saying they
   * belong together or to what.
   *
   * `null` items are dropped so callers can inline conditionals.
   */
  metadata?: {items: Array<EntityHeaderMetadataItemProps | null>; label: string};
  /**
   * People related to this entity — who viewed it, who is participating in it.
   * Rendered as an avatar stack at the head of the stats row. Some can be muted
   * beside the others, and `total` counts people who aren't loaded. The slot
   * still renders nothing until at least one person is loaded.
   */
  people?: EntityHeaderPeopleProps;
  /**
   * Measurements about the entity. Right-aligned beside the title when there is
   * room; below the metadata row when there is not.
   *
   * The row is a list, and `label` names it — "Replay stats". Without it a
   * screen reader meets a run of numbers with nothing saying what they count.
   *
   * `null` items are dropped so callers can inline conditionals.
   */
  stats?: {items: Array<EntityHeaderStatProps | null>; label: string};
  /**
   * A single line of secondary text under the title, e.g. an error message.
   *
   * Unlike `metadata`, this row follows the content rather than the
   * declaration: there is no way to tell a subtitle that has not loaded from
   * one that was never passed. A subtitle arriving after the first paint adds
   * its line then.
   */
  subtitle?: React.ReactNode;
}

function getGridTemplate({
  hasStatsRow,
  hasContext,
}: {
  hasContext: boolean;
  hasStatsRow: boolean;
}) {
  if (!hasStatsRow) {
    return {
      columns: 'minmax(0, 1fr)',
      areas: hasContext ? `"title" "context"` : `"title"`,
    } as const;
  }

  return {
    columns: {zero: 'minmax(0, 1fr)', xl: 'minmax(0, 1fr) minmax(0, max-content)'},
    areas: hasContext
      ? {
          zero: `"title" "context" "stats"`,
          // One source order cannot match both templates, so it follows the
          // stacked one, where reading order and visual order agree.
          xl: `"title stats" "context context"`,
        }
      : {zero: `"title" "stats"`, xl: `"title stats"`},
  } as const;
}

/**
 * The band of entity context that sits directly below the TopBar on a detail
 * page: what this thing is, how it is doing, and a few facts about it.
 *
 * Breadcrumbs, the page `h1`, and global actions belong to the TopBar and its
 * slots — this component deliberately does not duplicate them.
 *
 * Every slot except `title` is optional, and the layout adapts to whichever are
 * present.
 */
export function EntityHeader({
  isLoading,
  maxWidth,
  metadata,
  stats,
  people,
  subtitle,
  title,
}: EntityHeaderProps) {
  const theme = useTheme();
  const hasParentQueryContainer = useHasContainerQuery();

  const visibleStats = (stats?.items ?? [])
    .map((stat, index) => ({stat, index}))
    .filter((entry): entry is {index: number; stat: EntityHeaderStatProps} =>
      Boolean(entry.stat)
    );

  const peopleLoading = Boolean(people) && (isLoading || Boolean(people?.isLoading));
  // A slot that loads on its own schedule still leaves the region in flux, so
  // it has to count towards `aria-busy` as much as the header's own flag does.
  const isAnyLoading =
    Boolean(isLoading) ||
    peopleLoading ||
    visibleStats.some(({stat}) => Boolean(stat.isLoading));
  const hasPeople = Boolean(people) && (peopleLoading || (people?.users.length ?? 0) > 0);
  const hasStats = visibleStats.length > 0;
  // People and stats share the trailing row, but neither needs the other: the
  // row is there if either one is.
  const hasStatsRow = hasStats || hasPeople;
  const hasSubtitle = Boolean(subtitle);
  // While loading, declared, not resolved. A caller whose items are all gated
  // on a request has none of them on the first paint, and keying the row off
  // that would bring the whole row — and the height of the page below it — in
  // late. So every declared slot holds a skeleton, nulls included, and none is
  // resolved, since a value is often empty until its data lands. Once loaded,
  // each item is resolved here, once, so one that draws nothing never counts
  // as the row's last item.
  const metadataSlots: Array<{
    hasGraphic: boolean;
    index: number;
    item: ResolvedMetadataItem | null;
  }> = isLoading
    ? (metadata?.items ?? []).map((item, index) => ({
        index,
        item: null,
        hasGraphic: Boolean(item?.leadingGraphic),
      }))
    : (metadata?.items ?? []).flatMap((declared, index) => {
        const item = declared ? resolveMetadataItem(declared) : null;
        return item ? [{index, item, hasGraphic: false}] : [];
      });
  const hasMetadata = Boolean(metadata) && (isLoading || metadataSlots.length > 0);
  const hasContext = hasSubtitle || hasMetadata;

  const {columns, areas} = getGridTemplate({hasStatsRow, hasContext});

  const header = (
    <Grid
      as="header"
      padding="md xl"
      background="primary"
      borderBottomColor="primary"
      flexShrink={0}
      // Otherwise the band is simply empty until the data lands, and then
      // silently is not.
      aria-busy={isAnyLoading}
      columns={maxWidth ? `minmax(0, ${theme.container[maxWidth]})` : 'minmax(0, 1fr)'}
      justify="center"
    >
      <Grid columns={columns} areas={areas} gap="sm" align="start">
        <Container area="title" minWidth={0}>
          <EntityHeaderTitle {...title} isLoading={isLoading} />
        </Container>

        {hasContext && (
          <Stack area="context" minWidth={0}>
            {hasSubtitle && (
              <Flex align="center" minWidth={0} minHeight={CONTEXT_ROW_HEIGHT}>
                {isLoading ? (
                  <Placeholder width="320px" height={CONTEXT_TEXT_HEIGHT} />
                ) : (
                  <Text size="md" density="comfortable" ellipsis>
                    {subtitle}
                  </Text>
                )}
              </Flex>
            )}

            {hasMetadata && metadata && (
              <Flex
                role="list"
                aria-label={metadata.label}
                align="center"
                gap="md"
                wrap="wrap"
                minWidth={0}
              >
                {metadataSlots.map(({item, index, hasGraphic}, position) => {
                  const isLast = position === metadataSlots.length - 1;
                  const trailing = isLast ? null : <MetadataDivider />;
                  return item ? (
                    <EntityHeaderMetadataItem key={index} {...item} trailing={trailing} />
                  ) : (
                    <EntityHeaderMetadataItemSkeleton
                      key={index}
                      hasGraphic={hasGraphic}
                      trailing={trailing}
                    />
                  );
                })}
              </Flex>
            )}
          </Stack>
        )}
        {hasStatsRow && (
          <Flex
            area="stats"
            align="center"
            gap="xl"
            wrap="wrap"
            minHeight={ROW_HEIGHT}
            justifySelf={{zero: 'start', xl: 'end'}}
          >
            {hasPeople && people && (
              <EntityHeaderPeople {...people} isLoading={peopleLoading} />
            )}
            {/*
              People are not a stat, so they sit beside the list rather than
              inside it — a list whose items are not all stats cannot be named
              for them.
            */}
            {hasStats && stats && (
              <Flex
                as="ul"
                role="list"
                aria-label={stats.label}
                align="center"
                gap="xl"
                wrap="wrap"
                margin="0"
                padding="0"
                minHeight={ROW_HEIGHT}
              >
                {visibleStats.map(({stat, index}) => (
                  <EntityHeaderStat
                    key={index}
                    {...stat}
                    isLoading={isLoading || stat.isLoading}
                  />
                ))}
              </Flex>
            )}
          </Flex>
        )}
      </Grid>
    </Grid>
  );

  if (hasParentQueryContainer) {
    return header;
  }

  return (
    <Container containerType="inline-size" width="100%" flexShrink={0}>
      {header}
    </Container>
  );
}
