import {lazy, useMemo} from 'react';
import * as Sentry from '@sentry/react';

import {Text} from '@sentry/scraps/text';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {SEER_EMBED_ICONS} from 'sentry/components/seer/markdown/embeds/embedIcons';
import {defineSeerEmbed} from 'sentry/components/seer/markdown/embeds/utils';
import {NODE_ENV} from 'sentry/constants/env';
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
  /** The short ID, never a numeric ID. At least one of the two is set. */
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
 * shape it was handed. Returns null when neither id is usable.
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

  if (!groupId && !qualifiedShortId) {
    return null;
  }
  return {id: groupId, shortId: qualifiedShortId};
}

/**
 * Shared by the inline link and the block's header link, so the two cannot
 * drift. Prefers the short ID for the same reason `issueQuery` does: when Seer
 * sends a wrong group ID next to a correct short ID, the header link still
 * opens the issue the block's row shows. The issue route resolves either id.
 */
function getIssueHref({id, shortId}: IssueEmbedProps): string {
  return `/issues/${shortId ?? id}/`;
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

const MISSING_IDS_MESSAGE = '[Issue] embed has neither an id nor a shortId';

/**
 * Seer markdown re-renders on every streamed chunk, so report a missing id once
 * per level per page load rather than once per render.
 */
const reportedMissingIds = new Set<string>();

function reportMissingIds(level: 'block' | 'inline', receivedKeys: string[]) {
  if (NODE_ENV === 'development') {
    // eslint-disable-next-line no-console
    console.warn(MISSING_IDS_MESSAGE, {receivedKeys});
    return;
  }

  if (reportedMissingIds.has(level)) {
    return;
  }
  reportedMissingIds.add(level);

  Sentry.withScope(scope => {
    scope.setLevel('warning');
    scope.setTag('seer_embed.name', 'issue');
    scope.setTag('seer_embed.level', level);
    // The keys Seer did send, such as `issueId` or `short_id`, show how it
    // misnamed the ids. Same context key as `reportInvalidEmbed` uses.
    scope.setContext('seer_embed', {received_keys: receivedKeys});
    scope.setFingerprint(['seer-issue-embed-missing-ids']);
    Sentry.captureException(new Error(MISSING_IDS_MESSAGE));
  });
}

export const Issue = defineSeerEmbed({
  name: 'issue',
  render(props, level) {
    const ids = normalizeIds(props);
    if (!ids) {
      // With neither id there is nothing to link to or look up. Like a crashed
      // embed, only a block shows the error: inline it would sit mid-sentence.
      // The markdown pass copies the same embed to the clipboard, so it does
      // not report it a second time.
      if (level === 'markdown') {
        return null;
      }
      reportMissingIds(level, Object.keys(props));
      return level === 'block' ? (
        <SeerEmbedBlock title={t('Issue')} testId="seer-issue-embed">
          <Text variant="danger">
            {t("You can't see this issue because Seer didn't say which one it meant.")}
          </Text>
        </SeerEmbedBlock>
      ) : null;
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
