import {lazy, useMemo} from 'react';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {SEER_EMBED_ICONS} from 'sentry/components/seer/markdown/embeds/embedIcons';
import {defineSeerEmbed} from 'sentry/components/seer/markdown/embeds/utils';
import {t} from 'sentry/locale';

import {ResourceLink, type ResourceLinkFormatProps} from './resourceLink';
import {SeerEmbedBlock} from './seerEmbedBlock';

const LazyGroupList = lazy(async () => {
  const {GroupList} = await import('sentry/components/issues/groupList');
  return {default: GroupList};
});

interface IssueEmbedProps {
  /** The id the issue is linked by: the group ID, or the short ID when that is all there is. */
  id: string;
  shortId?: string;
}

/** A group ID is all digits; a short ID always carries its project slug. */
function isGroupId(value: string) {
  return /^\d+$/.test(value);
}

/**
 * Seer is asked for the group ID in `id` and the short ID in `shortId`, and
 * may send either one alone. It has also emitted ids loosely: bare numbers, a
 * short ID under `id`, or the group ID under `shortId`. Settle both once here so
 * nothing downstream has to ask what shape it was handed.
 */
function normalizeIds({
  id,
  shortId,
}: {
  id?: string | number;
  shortId?: string;
}): IssueEmbedProps | null {
  const linkId = id ?? shortId;
  // The schema requires one of the two, so this only guards the types.
  if (linkId === undefined) {
    return null;
  }
  // A numeric `shortId` is the group ID under the wrong name. Dropping it beats
  // passing it to `issue:`, which resolves short IDs only and would reject it.
  return {
    id: String(linkId),
    shortId: shortId && !isGroupId(shortId) ? shortId : undefined,
  };
}

/** Shared by the inline link and the block's header link, so the two cannot drift. */
function getIssueHref(id: string): string {
  return `/issues/${id}/`;
}

/**
 * What a reader should see the issue called: the short ID when Seer sent one,
 * the group ID only as a fallback. Shared so the inline link and the block's
 * heading name the same issue the same way.
 */
function getIssueTitle({id, shortId}: IssueEmbedProps): string {
  return shortId ?? id;
}

function IssueLink({format, id, shortId}: IssueEmbedProps & ResourceLinkFormatProps) {
  return (
    <ResourceLink
      format={format}
      icon={SEER_EMBED_ICONS.issue}
      href={getIssueHref(id)}
      title={getIssueTitle({id, shortId})}
    />
  );
}

/** `issue:` resolves short IDs only, so a group ID has to go through `issue.id:`. */
function issueQuery({id, shortId}: IssueEmbedProps) {
  if (shortId) {
    return `issue:${shortId}`;
  }
  return isGroupId(id) ? `issue.id:${id}` : `issue:${id}`;
}

function SingleIssueBlock({id, shortId}: IssueEmbedProps) {
  const queryParams = useMemo(
    () => ({
      query: issueQuery({id, shortId}),
      // Without a project the endpoint searches only the viewer's team
      // projects, so an issue in any other project would render as empty.
      project: ALL_ACCESS_PROJECTS,
      limit: '1',
    }),
    [id, shortId]
  );

  return (
    // Left expanded, the card's default: one row, with nothing worth hiding
    // behind a closed panel.
    <SeerEmbedBlock
      href={getIssueHref(id)}
      icon={SEER_EMBED_ICONS.issue}
      linkLabel={t('View Issue')}
      padding="0"
      testId="seer-issue-embed"
      title={getIssueTitle({id, shortId})}
    >
      <LazyLoad
        LazyComponent={LazyGroupList}
        queryParams={queryParams}
        withChart
        withColumns={[]}
        withHeader={false}
        withPagination={false}
        border="none"
        canSelectGroups={false}
        useFilteredStats={false}
        numPlaceholderRows={1}
      />
    </SeerEmbedBlock>
  );
}

export const Issue = defineSeerEmbed({
  name: 'issue',
  render(props, level) {
    const ids = normalizeIds(props);
    if (!ids) {
      return null;
    }
    const {id, shortId} = ids;

    switch (level) {
      case 'block':
        return <SingleIssueBlock id={id} shortId={shortId} />;
      case 'markdown':
        return <IssueLink id={id} shortId={shortId} format="markdown" />;
      case 'inline':
        return <IssueLink id={id} shortId={shortId} />;
    }
  },
});
