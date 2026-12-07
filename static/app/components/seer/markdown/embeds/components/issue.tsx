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

/**
 * `id` holds only the numeric group ID and `shortId` only the short ID. At
 * least one of them is always present.
 */
type IssueEmbedProps =
  | {id: string; shortId: string}
  | {id: string; shortId?: undefined}
  | {shortId: string; id?: undefined};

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

  if (groupId) {
    return {id: groupId, shortId: qualifiedShortId};
  }
  if (qualifiedShortId) {
    return {shortId: qualifiedShortId};
  }
  // The schema requires one of the two, so this only guards the types.
  return null;
}

/**
 * Shared by the inline link and the block's header link, so the two cannot
 * drift. Links by the group ID, or by the short ID when that is all Seer sent;
 * the issue route resolves either.
 */
function getIssueHref(ids: IssueEmbedProps): string {
  return `/issues/${ids.id === undefined ? ids.shortId : ids.id}/`;
}

/**
 * What a reader should see the issue called: the short ID when Seer sent one,
 * the group ID only as a fallback. Shared so the inline link and the block's
 * heading name the same issue the same way.
 */
function getIssueTitle(ids: IssueEmbedProps): string {
  return ids.shortId === undefined ? ids.id : ids.shortId;
}

function IssueLink(props: IssueEmbedProps & ResourceLinkFormatProps) {
  return (
    <ResourceLink
      format={props.format}
      icon={SEER_EMBED_ICONS.issue}
      href={getIssueHref(props)}
      title={getIssueTitle(props)}
    />
  );
}

/** `issue:` resolves short IDs only, so a group ID has to go through `issue.id:`. */
function issueQuery(ids: IssueEmbedProps) {
  return ids.shortId === undefined ? `issue.id:${ids.id}` : `issue:${ids.shortId}`;
}

function SingleIssueBlock(props: IssueEmbedProps) {
  const query = issueQuery(props);
  const queryParams = useMemo(
    () => ({
      query,
      // Without a project the endpoint searches only the viewer's team
      // projects, so an issue in any other project would render as empty.
      project: ALL_ACCESS_PROJECTS,
      limit: '1',
    }),
    [query]
  );

  return (
    // Left expanded, the card's default: one row, with nothing worth hiding
    // behind a closed panel.
    <SeerEmbedBlock
      href={getIssueHref(props)}
      icon={SEER_EMBED_ICONS.issue}
      linkLabel={t('View Issue')}
      padding="0"
      testId="seer-issue-embed"
      title={getIssueTitle(props)}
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

    switch (level) {
      case 'block':
        return <SingleIssueBlock {...ids} />;
      case 'markdown':
        return <IssueLink {...ids} format="markdown" />;
      case 'inline':
        return <IssueLink {...ids} />;
    }
  },
});
