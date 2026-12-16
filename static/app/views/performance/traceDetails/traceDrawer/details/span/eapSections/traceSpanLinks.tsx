import type {Location} from 'history';

import {Link} from '@sentry/scraps/link';
import type {Theme} from '@sentry/scraps/theme';

import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {
  getFieldRenderer,
  type RenderFunctionBaggage,
} from 'sentry/utils/discover/fieldRenderers';
import {useNavigate} from 'sentry/utils/useNavigate';
import {
  AttributesTree,
  type AttributesFieldRender,
} from 'sentry/views/explore/components/traceItemAttributes/attributesTree';
import {
  type TraceItemResponseAttribute,
  type TraceItemResponseLink,
} from 'sentry/views/explore/hooks/useTraceItemDetails';
import {
  getSpanLinkType,
  isSpanLinkTypeAttribute,
} from 'sentry/views/performance/traceDetails/getSpanLinkType';
import {TraceDrawerComponents} from 'sentry/views/performance/traceDetails/traceDrawer/details/styles';
import {TraceDrawerSection} from 'sentry/views/performance/traceDetails/traceDrawer/details/traceDrawerSection';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import type {BaseNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/baseNode';
import type {EapSpanNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/eapSpanNode';
import {useTraceStateDispatch} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';
import {getTraceDetailsUrl} from 'sentry/views/performance/traceDetails/traceUrl';
import {TraceLayoutTabKeys} from 'sentry/views/performance/traceDetails/useTraceLayoutTabs';

interface TraceSpanLinksProps {
  links: TraceItemResponseLink[];
  location: Location;
  node: EapSpanNode;
  onTabScrollToNode: (node: BaseNode) => void;
  organization: Organization;
  theme: Theme;
  traceId: string;
  tree?: TraceTree;
}

const UNTYPED_LINK_NAME = 'link';

/**
 * Names each link's tree group after its link type, or `link` without a type.
 * The tree merges groups with the same name, so repeats get a counter: `cache_origin (2)`.
 */
function getNamedLinks(
  links: TraceItemResponseLink[]
): Array<{groupName: string; link: TraceItemResponseLink}> {
  const getName = (link: TraceItemResponseLink) =>
    getSpanLinkType(link) ?? UNTYPED_LINK_NAME;
  const totals = new Map<string, number>();
  for (const link of links) {
    const name = getName(link);
    totals.set(name, (totals.get(name) ?? 0) + 1);
  }
  const seen: Record<string, number> = {};

  return links.map(link => {
    const name = getName(link);
    if (totals.get(name) === 1) {
      return {link, groupName: name};
    }
    seen[name] = (seen[name] ?? 0) + 1;
    return {link, groupName: `${name} (${seen[name]})`};
  });
}

export function TraceSpanLinks({
  tree,
  links,
  node,
  organization,
  location,
  theme,
  traceId,
  onTabScrollToNode,
}: TraceSpanLinksProps) {
  const traceDispatch = useTraceStateDispatch();
  const navigate = useNavigate();

  function onLinkClick(
    event: React.MouseEvent,
    link: TraceItemResponseLink,
    spanId?: string
  ) {
    if (event.metaKey || event.altKey || event.ctrlKey || event.shiftKey) {
      return;
    }
    if (!tree || link.traceId !== traceId) {
      traceDispatch({type: 'minimize drawer', payload: true});
      return;
    }
    event.preventDefault();
    if (spanId) {
      const spanNode = tree.root.findChild(child => child.matchById(spanId));
      if (spanNode) {
        onTabScrollToNode(spanNode);
      }
    }
  }

  const customRenderers: AttributesFieldRender<RenderFunctionBaggage>['renderers'] = {};

  const traceIdRenderer = getFieldRenderer('trace', {});
  const spanIdRenderer = getFieldRenderer('span_id', {});

  const renderBaggage = {organization, location, navigate, theme};

  const linksAsAttributes: TraceItemResponseAttribute[] = getNamedLinks(links).flatMap(
    ({link, groupName: prefix}) => {
      const target = {
        organization,
        location,
        traceSlug: link.traceId,
        timestamp: node.value.start_timestamp,
        tab: TraceLayoutTabKeys.WATERFALL,
      };
      customRenderers[`${prefix}.trace_id`] = () => (
        <Link to={getTraceDetailsUrl(target)} onClick={event => onLinkClick(event, link)}>
          {traceIdRenderer({trace: link.traceId}, renderBaggage)}
        </Link>
      );
      customRenderers[`${prefix}.span_id`] = () => (
        <Link
          to={getTraceDetailsUrl({...target, spanId: link.itemId})}
          onClick={event => onLinkClick(event, link, link.itemId)}
        >
          {spanIdRenderer({span_id: link.itemId}, renderBaggage)}
        </Link>
      );

      return [
        {name: `${prefix}.trace_id`, type: 'str', value: link.traceId},
        {name: `${prefix}.span_id`, type: 'str', value: link.itemId},
        ...(link.sampled === undefined
          ? []
          : [{name: `${prefix}.sampled`, type: 'bool' as const, value: link.sampled}]),
        // The link type is the group name already.
        ...(link.attributes || [])
          .filter(attribute => !isSpanLinkTypeAttribute(attribute.name))
          .map(attribute => ({
            ...attribute,
            name: `${prefix}.attributes.${attribute.name}`,
          })),
      ];
    }
  );

  return (
    <TraceDrawerSection
      sectionKey="span-links"
      persistCollapse
      initialCollapse
      title={
        <TraceDrawerComponents.SectionTitleWithQuestionTooltip
          title={t('Links')}
          tooltipText={t(
            'Span links are used to describe relationships between spans beyond parent-child relationships.'
          )}
        />
      }
    >
      <AttributesTree
        attributes={linksAsAttributes}
        columnCount={1}
        config={{disableActions: true}}
        rendererExtra={{theme, location, navigate, organization}}
        renderers={customRenderers}
      />
    </TraceDrawerSection>
  );
}
