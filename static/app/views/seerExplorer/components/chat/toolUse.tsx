import {Fragment, useCallback, useMemo} from 'react';
import {keyframes} from '@emotion/react';
import styled from '@emotion/styled';
import {IconLink} from '@sentry/icons/link';
import type {LocationDescriptor} from 'history';
import {createSerializer, parseAsString} from 'nuqs';

import {
  MessageRow,
  ToolCall,
  ToolCallIndicator,
  getToolCallStatusLabel,
  type ToolCallStatus,
} from '@sentry/scraps/chat';
import {Checkbox} from '@sentry/scraps/checkbox';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {Disclosure} from '@sentry/scraps/disclosure';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {ProvidedFormattedQuery} from 'sentry/components/searchQueryBuilder/formattedQuery';
import {SeerMarkdown} from 'sentry/components/seer/markdown';
import {
  RESOURCE_KIND_ICON,
  type ResourceKind,
} from 'sentry/components/seer/markdown/embeds/components/resourceLink';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {
  callRecordDetail,
  callRecordFailure,
  callRecordInputQuery,
  callRecordLabel,
  fallbackCallLabel,
  callRecordStatus,
  visibleCallRecords,
} from 'sentry/views/seerExplorer/callRecords';
import {
  getValidToolLinks,
  resolveLink,
  subjectFromCallRecord,
  subjectFromToolLink,
} from 'sentry/views/seerExplorer/links';
import type {
  Block,
  CallRecord,
  TodoItem,
  ToolLink,
  ToolResult,
} from 'sentry/views/seerExplorer/types';
import {getToolsStringFromBlock} from 'sentry/views/seerExplorer/utils';

import type {ToolUseBlockProps} from './shared';
import {MessagePlaceholder, getBlockStatus, hasValidContent} from './shared';

// Result-status metadata rather than part of a link's identity: two entries pointing at the same
// target are the same link whether or not one side also reports the call failed or came back empty.
// Excluded from linkKey so the dedupe still matches a twin when only one channel carries them.
const LINK_STATUS_PARAMS = new Set(['is_error', 'empty_results']);

// Code Mode's tool names cover every action it can take, so "Used sentry_api_execute tool" names
// nothing. These rows are built from the calls the execute reported instead; the tool's own label
// is never rendered, and a call that produced nothing to show renders no row at all.
// The short names are the MCP server's and Seer's agent harness's, which Explorer may adopt.
export const CODE_MODE_TOOLS = new Set([
  'sentry_api_execute',
  'sentry_api_search',
  'execute',
  'search',
]);

// Which `ResourceKind` glyph a call row's reference chip shows, keyed by the `links.tsx` rule id
// that resolved it (`linkKind`) — not every rule has a Telemetry Icons entry (`get_project_details`
// falls back to the generic link icon below).
const LINK_KIND_RESOURCE_KIND: Partial<Record<string, ResourceKind>> = {
  get_issue_details: 'issue',
  get_event_details: 'issue',
  get_trace_waterfall: 'trace',
  get_span_details: 'span',
  get_replay_details: 'replay',
  get_profile_flamegraph: 'profiling',
  get_log_attributes: 'log',
  get_metric_attributes: 'metrics',
  telemetry_live_search: 'query',
};

// Identity for deduping a bus link against the positional row link. Params are sorted so the key
// does not depend on object key order — today both channels derive params from the same object, but
// this keeps the dedupe correct if that ever stops being true.
function linkKey(link: ToolLink) {
  const params = link.params ?? {};
  const sorted = Object.keys(params)
    .filter(k => !LINK_STATUS_PARAMS.has(k))
    .sort()
    .map(k => `${k}=${JSON.stringify(params[k])}`)
    .join(',');
  return `${link.kind}:${sorted}`;
}

/**
 * Whether `ToolCallList` will render anything for this block.
 *
 * `ToolCallList` suppresses a tool call that reported nothing, so a caller deciding whether to open
 * a container around it cannot go by `tool_calls.length` — that opens an empty box.
 *
 * The same terms as the per-call `hasContent` guard below, attributing progress and live rows the
 * way the list does: only to a call that has not settled.
 */
export function blockRendersToolContent(
  block: Block,
  latestTodos?: LatestTodos | null
): boolean {
  const toolCalls = block.message.tool_calls ?? [];
  if (!toolCalls.length) {
    return false;
  }
  const results = block.tool_results ?? [];
  const settledCallIds = new Set(results.flatMap(result => result?.tool_call_id ?? []));
  const pendingCallIds = toolCalls.flatMap(toolCall =>
    toolCall.id && !settledCallIds.has(toolCall.id) ? [toolCall.id] : []
  );

  if (latestTodos?.block === block) {
    return true;
  }
  // Live rows hang off the block, so the list can only attribute them to a lone pending call.
  if (block.live_calls?.length && pendingCallIds.length === 1) {
    return true;
  }
  // Progress narration stands in for rows until its call reports.
  if (
    (block.progress ?? []).some(
      event =>
        event?.token && event.message?.trim() && pendingCallIds.includes(event.token)
    )
  ) {
    return true;
  }
  if (
    results.some(result => {
      const structured = result?.structuredContent;
      return Boolean(
        structured?.calls?.length ||
        // Errored links render no row, and todos render only from the block holding the newest
        // snapshot — already checked above. Counting either unfiltered reopens the empty box.
        structured?.links?.some(link => link?.params?.is_error !== true) ||
        (structured && result.content.trimStart().startsWith('{%'))
      );
    })
  ) {
    return true;
  }
  const toolsUsed = getToolsStringFromBlock(block);
  return toolCalls.some(
    (toolCall, idx) => !CODE_MODE_TOOLS.has(toolCall.function) && Boolean(toolsUsed[idx])
  );
}

/**
 * How many call rows `ToolCallList` draws for this block, for a summary that has to agree with
 * the list once it is opened. A Code Mode execute counts the api calls it reported (or, while it
 * runs, the live mirror when only it is in flight); a classic tool counts once when it has a label.
 * Progress narration is left out: it stands in for rows only until its call reports.
 */
export function countToolCallRows(block: Block): number {
  const toolCalls = block.message.tool_calls ?? [];
  const results = block.tool_results ?? [];
  const settledCallIds = new Set(results.flatMap(result => result?.tool_call_id ?? []));
  const pendingCallIds = toolCalls.flatMap(toolCall =>
    toolCall.id && !settledCallIds.has(toolCall.id) ? [toolCall.id] : []
  );
  const toolsUsed = getToolsStringFromBlock(block);

  return toolCalls.reduce((count, toolCall, idx) => {
    const finished = toolCall.id
      ? (results.find(result => result?.tool_call_id === toolCall.id)?.structuredContent
          ?.calls ?? [])
      : [];
    const live =
      toolCall.id && pendingCallIds.length === 1 && pendingCallIds[0] === toolCall.id
        ? (block.live_calls ?? [])
        : [];
    const records = visibleCallRecords(finished.length ? finished : live).length;
    if (records) {
      return count + records;
    }
    return count + (!CODE_MODE_TOOLS.has(toolCall.function) && toolsUsed[idx] ? 1 : 0);
  }, 0);
}

export function ToolUseBlock({
  block,
  showThinking,
  blocks,
  getPageReferrer,
}: ToolUseBlockProps) {
  const latestTodos = useMemo(() => findLatestTodos(blocks), [blocks]);

  if (block.loading && !block.message.tool_calls) {
    return <MessagePlaceholder />;
  }

  // Each row gets its own MessageRow rather than sharing one. A Code Mode execute makes several
  // api calls under a single tool call, but the reader has no notion of that grouping — an api
  // call is a thing that happened, exactly like a classic tool call, and packing several into one
  // row makes an execute that made three calls look different from three that made one each.
  return (
    <Fragment>
      {showThinking && hasValidContent(block.message.thinking_content) && (
        <MessageRow from="assistant" density="compact">
          <Disclosure size="sm">
            <Disclosure.Title>
              <Text size="sm" variant="muted" monospace>
                {t('Thinking')}
              </Text>
            </Disclosure.Title>
            <Disclosure.Content>
              <SeerMarkdown raw={block.message.thinking_content} />
            </Disclosure.Content>
          </Disclosure>
        </MessageRow>
      )}
      {block.message.tool_calls ? (
        <ToolCallList
          block={block}
          latestTodos={latestTodos}
          getPageReferrer={getPageReferrer}
        />
      ) : null}
    </Fragment>
  );
}

function useToolLinks(block: Block) {
  const organization = useOrganization();
  const {projects} = useProjects();

  const {sortedToolLinks, toolCallToLinkIndexMap} = useMemo(() => {
    return getValidToolLinks(
      block.tool_links || [],
      block.tool_results || [],
      block.message.tool_calls || [],
      organization,
      projects
    );
  }, [
    block.tool_links,
    block.tool_results,
    block.message.tool_calls,
    organization,
    projects,
  ]);

  const toolLinkByCallId = useMemo(() => {
    const map = new Map<string, Record<string, any> | undefined>();
    (block.tool_results || []).forEach((result, idx) => {
      if (result?.tool_call_id) {
        map.set(result.tool_call_id, block.tool_links?.[idx]?.params);
      }
    });
    return map;
  }, [block.tool_links, block.tool_results]);

  // The positional links as seer sent them, before getValidToolLinks drops errored/unbuildable
  // ones. Used only to dedupe the bus against the positional channel: an errored link still has to
  // suppress its bus twin even though it never renders as a row link itself.
  const rawToolLinkByCallId = useMemo(() => {
    const map = new Map<string, ToolLink>();
    (block.tool_results || []).forEach((result, idx) => {
      const link = block.tool_links?.[idx];
      if (result?.tool_call_id && link) {
        map.set(result.tool_call_id, link);
      }
    });
    return map;
  }, [block.tool_links, block.tool_results]);

  // The links bus (code-mode-effects-registry): a tool result carries its own deep-links in
  // structuredContent.links as a {kind, params} list. Keyed by tool_call_id, so a result can hold
  // many with no index alignment. When present, this is the source of truth for that result's
  // links; when absent, we fall back to the positional block.tool_links below.
  const busLinksByCallId = useMemo(() => {
    const map = new Map<string, ToolLink[]>();
    (block.tool_results || []).forEach(result => {
      const links = result?.structuredContent?.links;
      if (result?.tool_call_id && links?.length) {
        map.set(result.tool_call_id, links);
      }
    });
    return map;
  }, [block.tool_results]);

  const structuredContentMarkdownByCallId = useMemo(() => {
    const map = new Map<string, ToolResult>();
    (block.tool_results || []).forEach(result => {
      if (
        result?.tool_call_id &&
        result.structuredContent &&
        result.content.trimStart().startsWith('{%')
      ) {
        map.set(result.tool_call_id, result);
      }
    });
    return map;
  }, [block.tool_results]);

  // The calls a Code Mode execute made (codemode-call-visibility). Keyed by tool_call_id like the
  // links bus: `sentry_api_execute` is one tool name for every action, so the rows come from what
  // the sandbox did rather than from the tool's name.
  const callRecordsByCallId = useMemo(() => {
    const map = new Map<string, CallRecord[]>();
    (block.tool_results || []).forEach(result => {
      const calls = result?.structuredContent?.calls;
      if (result?.tool_call_id && calls?.length) {
        map.set(result.tool_call_id, calls);
      }
    });
    return map;
  }, [block.tool_results]);

  // The tool calls that have reported back. A result means the call returned, whatever it did or
  // did not carry, which is what tells a row whether anything is still in flight.
  const settledCallIds = useMemo(
    () =>
      new Set((block.tool_results ?? []).flatMap(result => result?.tool_call_id ?? [])),
    [block.tool_results]
  );

  // While an execute is still running there is no tool result yet, so seer mirrors its calls onto
  // the block itself. Those rows are what make a long run legible; they are replaced by the
  // per-result records above the moment the execute finishes.
  //
  // The mirror lives on the block, not per tool call, so it can only be attributed to a call that
  // has not reported yet. With several still in flight there is no way to tell whose calls these
  // are, so it is shown on none of them rather than duplicated across all.
  // Grouped by the call that emitted them: an event names its own, so unlike the mirror below
  // several calls can be in flight and each still reports.
  const progressForCallId = useMemo(() => {
    const grouped = new Map<string, string[]>();
    for (const event of block.progress ?? []) {
      const message = event?.message?.trim();
      if (!event?.token || !message) {
        continue;
      }
      grouped.set(event.token, [...(grouped.get(event.token) ?? []), message]);
    }
    return grouped;
  }, [block.progress]);

  const liveCallsForCallId = useMemo(() => {
    const calls = block.live_calls ?? [];
    if (!calls.length) {
      return new Map<string, CallRecord[]>();
    }
    const pending = (block.message.tool_calls ?? []).flatMap(toolCall =>
      toolCall.id && !settledCallIds.has(toolCall.id) ? [toolCall.id] : []
    );

    return pending.length === 1
      ? new Map([[pending[0]!, calls]])
      : new Map<string, CallRecord[]>();
  }, [block.live_calls, block.message.tool_calls, settledCallIds]);

  return {
    sortedToolLinks,
    toolCallToLinkIndexMap,
    toolLinkByCallId,
    rawToolLinkByCallId,
    busLinksByCallId,
    structuredContentMarkdownByCallId,
    callRecordsByCallId,
    liveCallsForCallId,
    progressForCallId,
    settledCallIds,
    organization,
    projects,
  };
}

interface ToolCallListProps {
  block: Block;
  /**
   * Draw every call as a one-line {@link CompactToolCall}: a status dot and a title that links to
   * what the call looked at, with no request detail or reference chip. For surfaces that fold the
   * calls away behind a summary, where the reader only glances at them.
   */
  compact?: boolean;
  getPageReferrer?: () => string;
  /** The conversation's newest todo snapshot, from `findLatestTodos`. */
  latestTodos?: LatestTodos | null;
}

export function ToolCallList({
  block,
  compact,
  latestTodos,
  getPageReferrer,
}: ToolCallListProps) {
  const {
    sortedToolLinks,
    toolCallToLinkIndexMap,
    toolLinkByCallId,
    rawToolLinkByCallId,
    busLinksByCallId,
    structuredContentMarkdownByCallId,
    callRecordsByCallId,
    liveCallsForCallId,
    progressForCallId,
    settledCallIds,
    organization,
    projects,
  } = useToolLinks(block);
  const toolsUsed = getToolsStringFromBlock(block);
  const blockStatus = getBlockStatus(block);
  // Counts rows actually rendered, so the status tick lands on the first visible one rather than
  // on a Code Mode call that was suppressed.
  let rendered = 0;

  // `flatMap` into one row per call, each in its own MessageRow. How the run partitioned work into
  // blocks and tool calls is invisible to the reader, so it must not show up as spacing: one
  // execute that made three calls has to look exactly like three that made one each.
  return (
    <Fragment>
      {block.message.tool_calls?.flatMap((toolCall, idx) => {
        const correspondingLinkIndex = toolCallToLinkIndexMap.get(idx);
        const toolLinkParams = toolCall.id
          ? toolLinkByCallId.get(toolCall.id)
          : undefined;
        const hasLink = correspondingLinkIndex !== undefined;
        const positionalLink = hasLink
          ? sortedToolLinks[correspondingLinkIndex]
          : undefined;
        const toolUrl = positionalLink
          ? (resolveLink(subjectFromToolLink(positionalLink), {organization, projects})
              ?.url ?? null)
          : null;

        // Both channels' links stop propagation (so the click doesn't reach the blocks
        // container's handler) and report the same navigation analytics.
        const trackLinkClick = (kind: string) => (e: React.MouseEvent) => {
          e.stopPropagation();
          trackAnalytics('seer.explorer.global_panel.tool_link_navigation', {
            referrer: getPageReferrer?.() ?? '',
            organization,
            tool_kind: kind,
          });
        };

        const handleLinkClick = positionalLink
          ? trackLinkClick(positionalLink.kind)
          : undefined;

        // Render the checklist once per block, on the last tool-call row of whichever block holds
        // the newest snapshot — from either channel (codemode-structured-content-only).
        const isLastToolCall = idx === (block.message.tool_calls?.length ?? 0) - 1;
        const todos =
          isLastToolCall && latestTodos?.block === block ? latestTodos.todos : null;

        const failureTooltip = toolLinkParams?.is_error
          ? t('Tool call failed')
          : toolLinkParams?.empty_results
            ? t('Tool call returned empty results')
            : null;

        // Links bus: render the result's own links (structuredContent.links) as labeled links
        // below the row. Dedupe the one already shown as the positional row link (classic tools
        // populate both channels during migration), so a Code Mode execute's many links surface
        // while classic single-link rendering is unchanged. Errored links are dropped here for
        // the same reason getValidToolLinks drops them from the positional channel.
        //
        // Dedupe against the *raw* positional link, not the filtered `positionalLink`:
        // getValidToolLinks drops errored (and unbuildable) links, so a failed classic tool has no
        // `positionalLink` at all. Keying off that would leave its bus twin unmatched and render it
        // as a success link under a row that failed.
        const rawPositionalLink = toolCall.id
          ? rawToolLinkByCallId.get(toolCall.id)
          : undefined;
        const positionalKey = rawPositionalLink ? linkKey(rawPositionalLink) : null;
        const navItems = (toolCall.id ? (busLinksByCallId.get(toolCall.id) ?? []) : [])
          .filter(link => link.params?.is_error !== true)
          .filter(link => linkKey(link) !== positionalKey)
          .flatMap(link => {
            // Fail closed: a kind no rule resolves, or one whose rule declines, renders nothing.
            // Label and destination arrive together from the rule, so a link can no longer show up
            // with an internal function name like `get_log_attributes` as its visible text.
            const resolved = resolveLink(subjectFromToolLink(link), {
              organization,
              projects,
            });
            return resolved
              ? [{kind: resolved.id, label: resolved.label, url: resolved.url}]
              : [];
          });
        const structuredContentMarkdown = toolCall.id
          ? structuredContentMarkdownByCallId.get(toolCall.id)
          : undefined;

        // A Code Mode execute reports the calls it made; those describe the work far better than
        // its single tool name can, so they replace the generic row when present. Until the result
        // lands the block's live mirror stands in, so a running execute shows its progress.
        const finishedCalls = toolCall.id
          ? (callRecordsByCallId.get(toolCall.id) ?? [])
          : [];
        // Progress first: attributed by token, so it survives several calls in flight — exactly
        // when the mirror shows nothing. The mirror stays the fallback for an older seer.
        const progressLines = toolCall.id
          ? (progressForCallId.get(toolCall.id) ?? [])
          : [];
        const live = toolCall.id ? (liveCallsForCallId.get(toolCall.id) ?? []) : [];
        // A result exists, so the execute returned and nothing it reported is still running. Read
        // off the result itself rather than off the records it carried: a call that reports none
        // has still finished, and reading "settled" as "reported something" would leave any row
        // built from the live mirror spinning.
        const callsAreSettled = toolCall.id ? settledCallIds.has(toolCall.id) : false;
        // Bus destinations already claimed by a call row (same rule id). A Code Mode execute often
        // emits both a call record and a coarser bus link for the same entity; without this, the
        // residual nav path would repeat "View issue" under a row that already navigates there.
        //
        // `telemetry_live_search` is the exception: many searches in one execute share that kind, so
        // claiming it wholesale would starve later rows of their bus twins. Those are paired one
        // bus link at a time below instead.
        const claimedLinkKinds = new Set<string>();
        // Progress carries a string, so each line becomes a note-shaped record and rides the same
        // renderer. Negative ids keep them clear of the per-execute counter.
        const inFlightRows: CallRecord[] = progressLines.map((message, index) => ({
          id: -(index + 1),
          kind: 'note' as const,
          llm_description: message,
        }));
        // Progress describes work in flight, so it is stale the moment the call reports back —
        // seer clears it then, but an older seer or a failed clear must not leave narration
        // rendering as settled rows, least of all when a finished session is replayed.
        const inFlight = callsAreSettled ? [] : inFlightRows;
        const rowSource = finishedCalls.length
          ? finishedCalls
          : inFlight.length
            ? inFlight
            : live;
        const callRows = visibleCallRecords(rowSource)
          .map(record => {
            const subject = subjectFromCallRecord(record);
            const link = resolveLink(subject, {organization, projects});
            if (link && link.id !== 'telemetry_live_search') {
              claimedLinkKinds.add(link.id);
            }
            // The reference chip names the kind of place the link goes to (e.g. "View issue"),
            // not the row's own title — that already stands for the row. Re-resolving without the
            // title gets the rule's generic destination name even when seer shipped a custom one.
            const genericLink = link
              ? resolveLink({...subject, title: undefined}, {organization, projects})
              : null;
            return {
              record,
              // A rule that matched names the row; seer's own title stands for every other call.
              label: link?.label ?? callRecordLabel(record),
              url: link?.url ?? null,
              // The rule that fired, not `record.kind` — analytics keys `tool_kind` on which
              // destination was opened, and the record's own kind is only ever api/lib.
              linkKind: link?.id ?? record.kind,
              linkLabel: genericLink?.label ?? null,
            };
          })
          // Reported rather than deleted — a row should never disappear for want of wording — but
          // given a generic label, since a raw route reads worse than no row at all.
          .map(row => ({...row, label: row.label ?? fallbackCallLabel(row.record)}));

        const residualNavItems = navItems.filter(
          item => !claimedLinkKinds.has(item.kind)
        );
        // Telemetry rows need the bus one-for-one. The bus carries the authoritative translated
        // destination (query, project_slugs, stats_period); the call row carries the useful title.
        // Always take the bus url when pairing — a stamped row may already resolve from query alone
        // and miss project filters the bus still has. Consume the twin either way so "View …" is
        // not repeated under a row that already navigates there. Order is preserved so N searches
        // pair with N bus links without starving siblings.
        const linkedCallRows = callRows.map(row => {
          if (row.record.name !== 'telemetry_live_search') {
            return row;
          }
          const navItemIndex = residualNavItems.findIndex(
            item => item.kind === 'telemetry_live_search'
          );
          if (navItemIndex === -1) {
            return row;
          }
          const [navItem] = residualNavItems.splice(navItemIndex, 1);
          if (!navItem) {
            return row;
          }
          return {
            ...row,
            url: navItem.url,
            linkKind: navItem.kind,
            linkLabel: navItem.label,
          };
        });

        const isCodeMode = CODE_MODE_TOOLS.has(toolCall.function);
        const toolString = isCodeMode ? '' : (toolsUsed[idx] ?? '');

        // Nothing to say: a Code Mode call whose label is suppressed and which reported no calls,
        // todos, links or markdown would render an empty row with a lone status tick.
        // Use residual nav items, not the pre-pairing list: consumed destinations no longer render.
        const hasContent =
          Boolean(toolString) ||
          linkedCallRows.length > 0 ||
          residualNavItems.length > 0 ||
          Boolean(todos) ||
          Boolean(structuredContentMarkdown);
        if (!hasContent) {
          return [];
        }
        const key = toolCall.id ?? `${toolCall.function}-${idx}`;

        // Both sources normalize to the same row shape. A classic tool contributes one row for
        // itself; a Code Mode call contributes one per api call it made, each rendered as the
        // shared `ToolCall` so the Explorer and the agent's markdown surface look identical.
        const rows: React.ReactNode[] = linkedCallRows.length
          ? linkedCallRows.map(({record, label, url, linkKind, linkLabel}) => (
              <CodeModeCallRow
                key={`${key}-${record.id}`}
                compact={compact}
                record={record}
                label={label}
                url={url}
                linkLabel={linkLabel}
                resourceKind={LINK_KIND_RESOURCE_KIND[linkKind]}
                settled={callsAreSettled}
                onLinkClick={trackLinkClick(linkKind)}
              />
            ))
          : toolString
            ? [
                <CallRow
                  key={key}
                  compact={compact}
                  row={{
                    label: toolString,
                    url: toolUrl,
                    failure: failureTooltip,
                    // Only the first classic row shows the block status; call rows carry their own.
                    // oxlint-disable-next-line react/immutability
                    status: ++rendered === 1 ? blockStatus : undefined,
                  }}
                  onLinkClick={handleLinkClick}
                />,
              ]
            : // A Code Mode call has no label of its own, so with no call rows there is nothing to
              // put in a row — `hasContent` got us here for the trailing surfaces (todos, markdown,
              // links), and rendering the empty label anyway is the lone status tick that guard
              // exists to avoid.
              [];

        // Trailing per-tool-call surfaces. These belong to the call as a whole rather than to any
        // one row, so they follow its rows rather than sitting inside one.
        //
        // Residual bus links only — destinations already claimed by or paired with a call row were
        // filtered out above. Any links that do not describe a visible call still render here.
        if (residualNavItems.length > 0) {
          rows.push(
            <NavLinks
              key={`${key}-links`}
              navItems={residualNavItems}
              onNavLinkClick={trackLinkClick}
            />
          );
        }
        if (structuredContentMarkdown) {
          rows.push(
            <SeerMarkdown
              key={`${key}-markdown`}
              raw={structuredContentMarkdown.content}
              structuredContent={structuredContentMarkdown.structuredContent}
            />
          );
        }
        if (todos) {
          rows.push(<TodoList key={`${key}-todos`} todos={todos} />);
        }
        // A compact list sits inside its caller's own stack, which spaces the rows; a chat row's
        // padding would push them off the edge the caller's other content starts at.
        return rows.map((row, rowIdx) =>
          compact ? (
            <Fragment key={`${key}-row-${rowIdx}`}>{row}</Fragment>
          ) : (
            <MessageRow key={`${key}-row-${rowIdx}`} from="assistant" density="compact">
              {row}
            </MessageRow>
          )
        );
      })}
    </Fragment>
  );
}

const OPEN_TRACE_PATHNAME = /\/trace\/[^/]+\/$/;

// The open trace's target params. A new link clears these and sets only its own.
const openTraceTargetParsers = {
  eventId: parseAsString,
  node: parseAsString,
  revealNode: parseAsString,
  targetId: parseAsString,
};

/**
 * Rules build a trace link with only its target, so following one to the trace that is already open
 * would drop the zoom, tab and filters the page has. Keep those and replace only the target. The open
 * waterfall only reads `node` on load, so the span target is passed as `revealNode`.
 */
function useKeepOpenTraceQuery() {
  const location = useLocation();
  return useCallback(
    (url: LocationDescriptor): LocationDescriptor => {
      if (
        typeof url === 'string' ||
        url.pathname !== location.pathname ||
        !OPEN_TRACE_PATHNAME.test(location.pathname)
      ) {
        return url;
      }
      const {query: linkQuery, ...link} = url;
      const {node, ...target} = linkQuery ?? {};
      const serialize = createSerializer({
        ...openTraceTargetParsers,
        ...Object.fromEntries(Object.keys(target).map(key => [key, parseAsString])),
      });
      return {
        ...link,
        search: serialize(location.search, {
          eventId: null,
          node: null,
          targetId: null,
          ...target,
          revealNode: typeof node === 'string' ? node : null,
        }),
      };
    },
    [location]
  );
}

interface NavItem {
  /** The rule that resolved the link, for analytics. */
  kind: string;
  /** Resolved at construction, so an unlabeled kind never reaches the renderer. */
  label: string;
  url: LocationDescriptor;
}

/** A classic tool-call row, normalized to a label with an optional link. */
interface RenderRow {
  failure: string | null;
  /** Resolved at construction, so an unlabeled row never reaches the renderer. */
  label: string;
  status: ToolCallStatus | undefined;
  url: LocationDescriptor | null;
  /** A short word after a failed call's label, e.g. its HTTP status. Compact rows only. */
  failureLabel?: string;
}

/**
 * A call's status as a dot: grey while it waits, grey and fading in and out while it runs, green
 * once it succeeds and red when it fails. Quieter than `ToolCallIndicator`'s spinner and icons, for
 * a list the reader only glances at.
 *
 * Drawn here rather than with `StatusIndicator`, whose green and red are its most vibrant fills;
 * these take the moderate ones.
 */
function ToolCallDot({status}: {status: ToolCallStatus}) {
  if (status === 'content') {
    return null;
  }
  const inFlight = status === 'loading' || status === 'pending';
  return (
    <Dot
      data-status={status}
      // In flight, like the spinner it stands in for, so a change is announced.
      role={inFlight ? 'status' : 'img'}
      aria-label={getToolCallStatusLabel(status, t)}
    />
  );
}

const dotFade = keyframes`
  50% {
    opacity: 0.35;
  }
`;

const Dot = styled('span')`
  flex-shrink: 0;
  width: 8px;
  height: 8px;
  border-radius: ${p => p.theme.radius.full};
  background: ${p => p.theme.tokens.graphics.neutral.moderate};

  &[data-status='success'] {
    background: ${p => p.theme.tokens.graphics.success.moderate};
  }
  &[data-status='failure'] {
    background: ${p => p.theme.tokens.graphics.danger.moderate};
  }
  &[data-status='mixed'] {
    background: ${p => p.theme.tokens.graphics.warning.moderate};
  }
  &[data-status='loading'] {
    animation: ${dotFade} 1.2s ease-in-out infinite;
  }

  @media (prefers-reduced-motion: reduce) {
    animation: none;
  }
`;

/**
 * One classic tool-call row: a status tick, a monospace label, and an optional inline link.
 *
 * Code Mode api calls render through {@link CodeModeCallRow} (the shared `ToolCall`) instead — a
 * classic tool has no request to expand, so this stays the simpler label-plus-link shape whose link
 * lives on the label itself. A compact list draws every call this way, with a dot for the tick.
 */
function CallRow({
  compact,
  row,
  onLinkClick,
}: {
  row: RenderRow;
  compact?: boolean;
  onLinkClick?: (e: React.MouseEvent) => void;
}) {
  const keepOpenTraceQuery = useKeepOpenTraceQuery();
  const text = (
    <Tooltip title={row.failure ?? ''} disabled={!row.failure}>
      <ToolCallText size="xs" variant="muted" monospace>
        {row.label}
      </ToolCallText>
    </Tooltip>
  );
  const label = row.url ? (
    <ToolCallLink
      to={keepOpenTraceQuery(row.url)}
      onClick={onLinkClick}
      data-compact={compact || undefined}
    >
      {text}
      <ToolCallLinkIconWrapper>
        <ToolCallLinkIcon size="xs" />
      </ToolCallLinkIconWrapper>
    </ToolCallLink>
  ) : (
    <Flex as="span" display="inline-flex" align="center" gap="md" maxWidth="100%">
      {text}
    </Flex>
  );

  return (
    // Matches the block-level indicator's box so a call row's tick sits on the same vertical
    // rhythm.
    <Flex gap="sm" align="center" minWidth={0} maxWidth="100%">
      {/* One tick per row: a lib helper that fans out into three requests is three separate
          outcomes, and a single tick above the group could not say which of them failed. */}
      <Flex align="center" justify="center" width="12px" height="12px" flexShrink={0}>
        {row.status &&
          (compact ? (
            <ToolCallDot status={row.status} />
          ) : (
            <ToolCallIndicator status={row.status} />
          ))}
      </Flex>
      <Flex align="center" gap="sm" minWidth={0}>
        {label}
        {compact && row.status === 'failure' && row.failureLabel ? (
          <Text size="xs" variant="danger" monospace>
            {row.failureLabel}
          </Text>
        ) : null}
      </Flex>
    </Flex>
  );
}

interface CompactToolCallProps {
  status: ToolCallStatus;
  title: string;
  /** Why the call failed, shown when the reader hovers its title. */
  failure?: string | null;
  /** A short word after a failed call's title, e.g. its HTTP status `404`. */
  failureLabel?: string;
  onLinkClick?: (e: React.MouseEvent) => void;
  /** What the call looked at. The title links there. */
  to?: LocationDescriptor | null;
}

/**
 * One tool call on a single line: a status dot and the call's title, which links to what the call
 * looked at. How a compact {@link ToolCallList} draws its calls, for lists that sit behind a
 * summary and only need a glance.
 */
export function CompactToolCall({
  status,
  title,
  failure,
  failureLabel,
  onLinkClick,
  to,
}: CompactToolCallProps) {
  return (
    <CallRow
      compact
      row={{
        label: title,
        status,
        url: to ?? null,
        failure: failure ?? null,
        failureLabel,
      }}
      onLinkClick={onLinkClick}
    />
  );
}

/**
 * One Code Mode api call, rendered through the shared `ToolCall` so the Explorer and the agent's
 * markdown surface stay identical.
 *
 * The record's label becomes the title, its outcome the leading glyph, its navigable resource a
 * trailing link chip (a real anchor, so middle/cmd-click still work), and any transport failure its
 * output. The request it ran — and its bounded response body — hangs off the detail slot below the
 * title.
 */
function CodeModeCallRow({
  compact,
  record,
  label,
  url,
  linkLabel,
  resourceKind,
  settled,
  onLinkClick,
}: {
  label: string;
  linkLabel: string | null;
  record: CallRecord;
  resourceKind: ResourceKind | undefined;
  settled: boolean;
  url: LocationDescriptor | null;
  compact?: boolean;
  onLinkClick?: (e: React.MouseEvent) => void;
}) {
  const keepOpenTraceQuery = useKeepOpenTraceQuery();
  const detail = callRecordDetail(record);
  const failure = callRecordFailure(record);
  const inputQuery = callRecordInputQuery(record);
  // Falls back to the generic link glyph for a destination the Telemetry Icons board does not
  // cover yet (e.g. `get_project_details`) rather than rendering no icon at all.
  const Icon = resourceKind ? RESOURCE_KIND_ICON[resourceKind] : IconLink;
  const status = callRecordStatus(record, settled);
  const isFailure = status === 'failure';
  const failureLabel = isFailure && record.status ? String(record.status) : undefined;

  if (compact) {
    // The title stands for the destination, so it carries the link the chip would, and the
    // request detail is left out. A failed call keeps its reason on hover.
    return (
      <CompactToolCall
        status={status}
        title={label}
        to={isFailure ? null : url}
        failure={failure}
        failureLabel={failureLabel}
        onLinkClick={onLinkClick}
      />
    );
  }

  return (
    <ToolCall
      title={label}
      status={status}
      reference={
        url && !isFailure
          ? {
              value: linkLabel ?? t('Open'),
              to: keepOpenTraceQuery(url),
              icon: <Icon />,
              onClick: onLinkClick,
            }
          : undefined
      }
      failureLabel={failureLabel}
      input={inputQuery ? <ProvidedFormattedQuery query={inputQuery} /> : undefined}
      output={record.error && failure ? <Text size="sm">{failure}</Text> : undefined}
      notifications={!isFailure && failure ? [failure] : undefined}
    >
      {detail && !isFailure ? <RequestDetail detail={detail} /> : null}
    </ToolCall>
  );
}

/**
 * What the call actually ran, and what came back.
 *
 * Lives inside the `ToolCall`'s own collapsible panel, so it does not wrap itself in another
 * disclosure: the request line summarizes the call and the bounded response body (when there is
 * one) sits beneath it.
 */
function RequestDetail({
  detail,
}: {
  detail: NonNullable<ReturnType<typeof callRecordDetail>>;
}) {
  return (
    <Stack gap="xs" minWidth={0}>
      <Text size="xs" variant="muted" monospace wordBreak="break-all">
        {detail.request}
      </Text>
      {detail.body ? <CodeBlock language="json">{detail.body}</CodeBlock> : null}
    </Stack>
  );
}

export type LatestTodos = {block: Block; todos: TodoItem[]};

// A block's snapshot is fixed for a given block object (query structural sharing gives a changed
// block a new identity), so reuse one result per block. Otherwise every poll would hand memoized
// rows a fresh `latestTodos` object and re-render them all.
const latestTodosCache = new WeakMap<Block, LatestTodos>();

/**
 * The newest todo snapshot in the conversation and the block that carries it.
 *
 * A snapshot arrives on either channel: a classic `todo_write` writes `block.todos`, while Code Mode
 * returns it on a tool result's `structuredContent.todos`. Neither is converted into the other, so
 * both are walked in run order — blocks in sequence, and within a block its tool results in sequence,
 * with the legacy field first so a same-block collision resolves to the structured value. Returns
 * null when no block carries one.
 */
export function findLatestTodos(blocks?: Block[]): LatestTodos | null {
  let latestBlock: Block | null = null;
  let latestTodos: TodoItem[] | null = null;
  for (const block of blocks ?? []) {
    if (block.todos?.length) {
      latestBlock = block;
      latestTodos = block.todos;
    }
    for (const result of block.tool_results ?? []) {
      const todos = result?.structuredContent?.todos;
      if (todos?.length) {
        latestBlock = block;
        latestTodos = todos;
      }
    }
  }
  if (!latestBlock || !latestTodos) {
    return null;
  }
  const cached = latestTodosCache.get(latestBlock);
  if (cached?.todos === latestTodos) {
    return cached;
  }
  const latest = {block: latestBlock, todos: latestTodos};
  latestTodosCache.set(latestBlock, latest);
  return latest;
}

function NavLinks({
  navItems,
  onNavLinkClick,
}: {
  navItems: NavItem[];
  onNavLinkClick?: (kind: string) => (e: React.MouseEvent) => void;
}) {
  const keepOpenTraceQuery = useKeepOpenTraceQuery();
  return (
    <Stack as="ul" gap="xs" padding="0">
      {navItems.map((item, idx) => (
        <Flex key={`${item.kind}-${idx}`} as="li" gap="sm" align="center">
          {/* ToolCallText (not plain Text) so ToolCallLink's hover rule, which targets it by
              class, colors the label the same way it does the positional row link. */}
          <ToolCallLink
            to={keepOpenTraceQuery(item.url)}
            onClick={onNavLinkClick?.(item.kind)}
          >
            <ToolCallText size="xs" monospace>
              {item.label}
            </ToolCallText>
            <ToolCallLinkIconWrapper>
              <ToolCallLinkIcon size="xs" />
            </ToolCallLinkIconWrapper>
          </ToolCallLink>
        </Flex>
      ))}
    </Stack>
  );
}

function TodoList({todos}: {todos: TodoItem[]}) {
  return (
    <Stack as="ul" gap="sm" padding="0">
      {todos.map(todo => {
        const checked = todo.status === 'completed';
        return (
          <Flex key={todo.content} as="li" gap="sm" align="center">
            <Checkbox size="xs" checked={checked} readOnly />
            <Text size="xs" monospace strikethrough={checked} variant="muted">
              {todo.content}
            </Text>
          </Flex>
        );
      })}
    </Stack>
  );
}

const ToolCallText = styled(Text)`
  white-space: normal;
  overflow: visible;
  /* Disclosure.Title renders its children inside a Button, which centres wrapped text. These rows
     read as a list, so a title long enough to wrap must stay left-aligned like its siblings. */
  text-align: left;
  text-decoration: underline;
  text-decoration-color: transparent;
`;

const ToolCallLink = styled(Link)`
  display: inline-flex;
  align-items: center;
  gap: ${p => p.theme.space.md};
  max-width: 100%;
  padding: 0;
  cursor: pointer;
  text-decoration: none;
  font-weight: ${p => p.theme.font.weight.sans.medium};

  /* Every compact row reads the same until it is hovered, linked or not. */
  &[data-compact] {
    font-weight: inherit;
  }

  &:hover {
    ${ToolCallText} {
      color: ${p => p.theme.tokens.interactive.link.accent.hover};
      text-decoration-color: ${p => p.theme.tokens.interactive.link.accent.hover};
    }
  }
`;

const ToolCallLinkIconWrapper = styled('span')`
  display: inline-flex;
  flex-shrink: 0;
  visibility: hidden;

  ${ToolCallLink}:hover & {
    visibility: visible;
  }
`;

const ToolCallLinkIcon = styled(IconLink)`
  color: ${p => p.theme.tokens.content.secondary};
  flex-shrink: 0;

  ${ToolCallLink}:hover & {
    color: ${p => p.theme.tokens.interactive.link.accent.hover};
  }
`;
