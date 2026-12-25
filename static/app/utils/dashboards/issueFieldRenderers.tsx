import {Fragment} from 'react';
import type {Path} from 'react-router';
import type {Theme} from '@emotion/react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';

import {ExternalLink, Link} from '@sentry/scraps/link';
import {Tooltip} from '@sentry/scraps/tooltip';

import {Count} from 'sentry/components/count';
import {extractSelectionParameters} from 'sentry/components/pageFilters/parse';
import {getRelativeSummary} from 'sentry/components/timeRangeSelector/utils';
import {DEFAULT_STATS_PERIOD} from 'sentry/constants';
import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import type {EventData, MetaType} from 'sentry/utils/discover/eventView';
import {EventView} from 'sentry/utils/discover/eventView';
import type {FieldFormatterRenderFunctionPartial} from 'sentry/utils/discover/fieldRenderers';
import {getFieldRenderer} from 'sentry/utils/discover/fieldRenderers';
import {SavedQueryDatasets} from 'sentry/utils/discover/savedQueryDatasets';
import {Container, FieldShortId, OverflowLink} from 'sentry/utils/discover/styles';
import * as qs from 'sentry/utils/url/qs';
import {hasDatasetSelector} from 'sentry/views/dashboards/utils';
import {FieldKey} from 'sentry/views/dashboards/widgetBuilder/issueWidget/fields';
import {QuickContextHoverWrapper} from 'sentry/views/discover/table/quickContext/quickContextWrapper';
import {ContextType} from 'sentry/views/discover/table/quickContext/utils';

import {IssueAssignee} from './issueAssignee';

/**
 * Types, functions and definitions for rendering fields in discover results.
 */
type RenderFunctionBaggage = {
  location: Pick<Path, 'search'>;
  organization: Organization;
  eventView?: EventView;
};

export type IssueRowMetadata = {
  assignedTo: Group['assignedTo'];
  links: Group['annotations'];
  owners: Group['owners'];
};

type SpecialFieldRenderFunc = (
  data: EventData,
  baggage: RenderFunctionBaggage,
  meta: MetaType
) => React.ReactNode;

type SpecialField = {renderFunc: SpecialFieldRenderFunc; sortField: string | null};

type SpecialFields = {
  assignee: SpecialField;
  count: SpecialField;
  events: SpecialField;
  issue: SpecialField;
  lifetimeCount: SpecialField;
  lifetimeEvents: SpecialField;
  lifetimeUserCount: SpecialField;
  lifetimeUsers: SpecialField;
  links: SpecialField;
  userCount: SpecialField;
  users: SpecialField;
};

function getIssueRowMetadata(
  meta: MetaType,
  issueId: string
): IssueRowMetadata | undefined {
  return meta.issueRowMetadata?.[issueId];
}

/**
 * "Special fields" either do not map 1:1 to an single column in the event database,
 * or they require custom UI formatting that can't be handled by the datatype formatters.
 */
const SPECIAL_FIELDS: SpecialFields = {
  issue: {
    sortField: null,
    renderFunc: (data, {organization, location}) => {
      const issueID = data['issue.id'];

      if (!issueID) {
        return (
          <Container>
            <FieldShortId shortId={`${data.issue}`} />
          </Container>
        );
      }

      const target = {
        pathname: `/organizations/${organization.slug}/issues/${issueID}/`,
        search: qs.stringifySearch({
          ...extractSelectionParameters(qs.parse(location.search)),
        }),
      };

      return (
        <QuickContextHoverWrapper
          dataRow={data}
          contextType={ContextType.ISSUE}
          organization={organization}
        >
          <OverflowLink to={target} aria-label={issueID}>
            <FieldShortId shortId={`${data.issue}`} />
          </OverflowLink>
        </QuickContextHoverWrapper>
      );
    },
  },
  assignee: {
    sortField: null,
    renderFunc: (data, _baggage, meta) => {
      const issueMetadata = getIssueRowMetadata(meta, data.id);

      return (
        <IssueAssignee
          groupId={data.id}
          projectId={data.projectId}
          projectSlug={data.project}
          assignedTo={issueMetadata?.assignedTo}
          owners={issueMetadata?.owners}
        />
      );
    },
  },
  lifetimeEvents: {
    sortField: null,
    renderFunc: (data, {organization}) =>
      issuesCountRenderer(data, organization, 'lifetimeEvents'),
  },
  lifetimeUsers: {
    sortField: null,
    renderFunc: (data, {organization}) =>
      issuesCountRenderer(data, organization, 'lifetimeUsers'),
  },
  events: {
    sortField: 'freq',
    renderFunc: (data, {organization}) =>
      issuesCountRenderer(data, organization, 'events'),
  },
  users: {
    sortField: 'user',
    renderFunc: (data, {organization}) =>
      issuesCountRenderer(data, organization, 'users'),
  },
  lifetimeCount: {
    sortField: null,
    renderFunc: (data, {organization}) =>
      issuesCountRenderer(data, organization, 'lifetimeEvents'),
  },
  lifetimeUserCount: {
    sortField: null,
    renderFunc: (data, {organization}) =>
      issuesCountRenderer(data, organization, 'lifetimeUsers'),
  },
  count: {
    sortField: null,
    renderFunc: (data, {organization}) =>
      issuesCountRenderer(data, organization, 'events'),
  },
  userCount: {
    sortField: null,
    renderFunc: (data, {organization}) =>
      issuesCountRenderer(data, organization, 'users'),
  },
  links: {
    sortField: null,
    renderFunc: (data, _baggage, meta) => {
      const links = getIssueRowMetadata(meta, data.id)?.links ?? [];

      return (
        <LinksContainer>
          {links.map((link, index) => (
            <ExternalLink key={index} href={link.url}>
              {link.displayName}
            </ExternalLink>
          ))}
        </LinksContainer>
      );
    },
  },
};

function isSpecialField(field: string): field is keyof SpecialFields {
  return Object.hasOwn(SPECIAL_FIELDS, field);
}

const issuesCountRenderer = (
  data: EventData,
  organization: Organization,
  field: 'events' | 'users' | 'lifetimeEvents' | 'lifetimeUsers'
) => {
  const {start, end, period} = data;
  const isUserField = !!/user/i.exec(field.toLowerCase());
  const primaryCount = data[field];
  const count = data[isUserField ? 'users' : 'events'];
  const lifetimeCount = data[isUserField ? 'lifetimeUsers' : 'lifetimeEvents'];
  const filteredCount = data[isUserField ? 'filteredUsers' : 'filteredEvents'];
  const discoverLink = getDiscoverUrl(data, organization);
  const filteredDiscoverLink = getDiscoverUrl(data, organization, true);
  const selectionDateString =
    !!start && !!end
      ? 'time range'
      : getRelativeSummary(period || DEFAULT_STATS_PERIOD).toLowerCase();
  return (
    <Container>
      <Tooltip
        skipWrapper
        aria-label={isUserField ? t('User count') : t('Event count')}
        title={
          <div data-tooltip-section>
            {filteredCount ? (
              <Fragment>
                <StyledLink to={filteredDiscoverLink}>
                  {t('Matching search filters')}
                  <WrappedCount value={filteredCount} />
                </StyledLink>
                <Divider />
              </Fragment>
            ) : null}
            <StyledLink to={discoverLink}>
              {t('Total in %s', selectionDateString)}
              <WrappedCount value={count} />
            </StyledLink>
            <Divider />
            <StyledContent>
              {t('Since issue began')}
              <WrappedCount value={lifetimeCount} />
            </StyledContent>
          </div>
        }
      >
        <span>
          {['events', 'users'].includes(field) && filteredCount ? (
            <Fragment>
              <Count value={filteredCount} />
              <SecondaryCount value={primaryCount} />
            </Fragment>
          ) : (
            <Count value={primaryCount} />
          )}
        </span>
      </Tooltip>
    </Container>
  );
};

const getDiscoverUrl = (
  data: EventData,
  organization: Organization,
  filtered?: boolean
) => {
  const commonQuery = {projects: [Number(data.projectId)]};
  const discoverView = EventView.fromSavedQuery({
    ...commonQuery,
    id: undefined,
    start: data.start,
    end: data.end,
    range: data.period,
    name: data.title,
    fields: ['title', 'release', 'environment', 'user', 'timestamp'],
    orderby: '-timestamp',
    query: `issue.id:${data.id}${filtered ? data.discoverSearchQuery : ''}`,
    version: 2,
  });
  const {pathname, query} = discoverView.getResultsViewUrlTarget(
    organization,
    false,
    hasDatasetSelector(organization) ? SavedQueryDatasets.ERRORS : undefined
  );
  return {pathname, search: qs.stringifySearch(query)};
};

export function getSortField(field: string): string | null {
  if (isSpecialField(field)) {
    return SPECIAL_FIELDS[field].sortField;
  }
  switch (field) {
    case FieldKey.LAST_SEEN:
      return 'date';
    case FieldKey.FIRST_SEEN:
      return 'new';
    default:
      return null;
  }
}

const contentStyle = (theme: Theme) => css`
  width: 100%;
  justify-content: space-between;
  display: flex;
  padding: ${theme.space.md} ${theme.space.lg};
`;

const StyledContent = styled('div')`
  ${p => contentStyle(p.theme)};
`;

const StyledLink = styled(Link)`
  ${p => contentStyle(p.theme)};
  color: ${p => p.theme.colors.gray500};
  &:hover {
    color: ${p => p.theme.colors.gray500};
    background: ${p => p.theme.tokens.interactive.transparent.neutral.background.hover};
  }
`;

const SecondaryCount = styled(Count)`
  :before {
    content: '/';
    padding-left: ${p => p.theme.space['2xs']};
    padding-right: ${p => p.theme.space['2xs']};
  }
`;

const WrappedCount = styled(({value, ...p}: any) => (
  <div {...p}>
    <Count value={value} />
  </div>
))`
  text-align: right;
  font-weight: ${p => p.theme.font.weight.sans.medium};
  font-variant-numeric: tabular-nums;
  padding-left: ${p => p.theme.space.xl};
  color: ${p => p.theme.tokens.content.secondary};
`;

const Divider = styled('div')`
  height: 1px;
  overflow: hidden;
  /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
  background-color: ${p => p.theme.tokens.border.secondary};
`;

const LinksContainer = styled('span')`
  white-space: nowrap;
`;

/**
 * Get the field renderer for the named field and metadata
 *
 * @param {String} field name
 * @param {object} metadata mapping.
 * @returns {Function}
 */
export function getIssueFieldRenderer(
  field: string,
  meta: MetaType
): FieldFormatterRenderFunctionPartial {
  if (isSpecialField(field)) {
    const specialField = SPECIAL_FIELDS[field];
    return (data, baggage) => specialField.renderFunc(data, baggage, meta);
  }

  return getFieldRenderer(field, meta, false);
}
