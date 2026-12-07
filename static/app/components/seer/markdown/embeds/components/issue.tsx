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
  /** The numeric group ID, never a short ID. */
  id?: string;
  /** The short ID, never a numeric ID. `normalizeIds` leaves at least one of the two set. */
  shortId?: string;
}

/** A group ID is all digits; a short ID always carries its project slug. */
function isGroupId(value: string) {
  return /^\d+$/.test(value);
}

/**
 * Seer is asked for the group ID in `id` and the short ID in `shortId`, and
 * may send either one alone. It has also emitted ids loosely: bare numbers, a
 * short ID under `id`, or the group ID under `shortId`. Sort each value into
 * the field its shape belongs to, once, so nothing downstream has to ask what
 * shape it was handed.
 */
function normalizeIds({
  id,
  shortId,
}: {
  id?: string | number;
  shortId?: string;
}): IssueEmbedProps | null {
  const fromId = id === undefined ? undefined : String(id);
  const groupId = [fromId, shortId].find(value => !!value && isGroupId(value));
  const qualifiedShortId = [shortId, fromId].find(value => !!value && !isGroupId(value));

  // The schema requires one of the two, so this only guards against an empty one.
  if (!groupId && !qualifiedShortId) {
    return null;
  }
  return {id: groupId, shortId: qualifiedShortId};
}

/**
 * Shared by the inline link and the block's header link, so the two cannot
 * drift. Links by the group ID, or by the short ID when that is all Seer sent;
 * the issue route resolves either.
 */
function getIssueHref({id, shortId}: IssueEmbedProps): string {
  return `/issues/${id ?? shortId}/`;
}

/**
 * What a reader should see the issue called: the short ID when Seer sent one,
 * the group ID only as a fallback. Shared so the inline link and the block's
 * heading name the same issue the same way.
 */
function getIssueTitle({id, shortId}: IssueEmbedProps): string {
  return shortId ?? id ?? '';
}

function IssueLink({format, id, shortId}: IssueEmbedProps & ResourceLinkFormatProps) {
  return (
    <ResourceLink
      format={format}
      icon={SEER_EMBED_ICONS.issue}
      href={getIssueHref({id, shortId})}
      title={getIssueTitle({id, shortId})}
    />
  );
}

/** `issue:` resolves short IDs only, so a group ID has to go through `issue.id:`. */
function issueQuery({id, shortId}: IssueEmbedProps) {
  return shortId ? `issue:${shortId}` : `issue.id:${id}`;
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
      href={getIssueHref({id, shortId})}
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
