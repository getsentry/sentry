import {useMemo, useState} from 'react';

import {Grid} from '@sentry/scraps/layout';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';

import {EventTags} from 'sentry/components/events/eventTags';
import {
  associateTagsWithMeta,
  getSentryDefaultTags,
  TagFilter,
  TagFilterData,
} from 'sentry/components/events/eventTags/util';
import {FoldSection} from 'sentry/components/foldSection/foldSection';
import {SectionKey} from 'sentry/components/foldSection/sectionKey';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Project} from 'sentry/types/project';

type Props = {
  event: Event;
  projectSlug: Project['slug'];
  ref?: React.Ref<HTMLDivElement>;
};

export function EventTagsDataSection({ref, event, projectSlug}: Props) {
  const sentryTags = getSentryDefaultTags();

  const [tagFilter, setTagFilter] = useState(TagFilter.ALL);
  const handleTagFilterChange = (value: TagFilter) => {
    setTagFilter(value);
  };

  const tagsWithMeta = useMemo(() => {
    return associateTagsWithMeta({tags: event.tags, meta: event._meta?.tags});
  }, [event.tags, event._meta?.tags]);

  const filteredTags = useMemo(() => {
    switch (tagFilter) {
      case TagFilter.ALL:
        return tagsWithMeta;
      case TagFilter.CUSTOM:
        return tagsWithMeta.filter(tag => !sentryTags.has(tag.key));
      default:
        return tagsWithMeta.filter(tag => TagFilterData[tagFilter].has(tag.key));
    }
  }, [tagFilter, tagsWithMeta, sentryTags]);

  const availableFilters = useMemo(() => {
    return Object.entries(TagFilterData)
      .filter(([, tagKeys]) => event.tags.some(tag => tagKeys.has(tag.key)))
      .map(([filter]) => filter);
  }, [event.tags]);

  const actions = (
    <Grid flow="column" align="center" gap="md">
      <SegmentedControl
        size="xs"
        aria-label={t('Filter tags')}
        value={tagFilter}
        onChange={handleTagFilterChange}
      >
        {[TagFilter.ALL, TagFilter.CUSTOM, ...availableFilters].map(v => (
          <SegmentedControl.Item key={v}>{v}</SegmentedControl.Item>
        ))}
      </SegmentedControl>
    </Grid>
  );

  return (
    <FoldSection
      title={t('Tags')}
      actions={actions}
      sectionKey={SectionKey.TAGS}
      ref={ref}
    >
      <EventTags
        event={event}
        projectSlug={projectSlug}
        tagFilter={tagFilter}
        filteredTags={filteredTags}
      />
    </FoldSection>
  );
}
