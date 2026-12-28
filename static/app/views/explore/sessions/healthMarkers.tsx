import {IconAdd} from '@sentry/icons/add';
import {IconEdit} from '@sentry/icons/edit';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {
  CompactSelect,
  MenuComponents,
  type SelectOption,
} from '@sentry/scraps/compactSelect';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {useModal} from '@sentry/scraps/modal';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';

import {markerRateField, useHealthMarkers, useSessionsAggregates} from './api';
import {LocalRulesBadge} from './classifierVerdicts';
import {HealthMarkerEditor} from './healthMarkerEditor';
import type {HealthMarker} from './types';

/**
 * A marker's rate is shown as a warning past this share of sessions.
 */
const MARKER_ALERT_RATE = 0.05;

/**
 * Where a marker comes from, to filter the readouts by.
 */
export const MARKER_SOURCES = ['default', 'saved', 'classifier'] as const;
export type MarkerSource = (typeof MARKER_SOURCES)[number];

export function markerSource(marker: HealthMarker): MarkerSource {
  if (marker.source) {
    return marker.source;
  }
  return marker.isDefault ? 'default' : 'saved';
}

const SOURCE_LABELS: Record<MarkerSource, string> = {
  default: t('Default'),
  saved: t('Custom'),
  classifier: t('Classifiers'),
};

/**
 * The markers of the selected projects. A classifier's marker shows only where
 * its project is selected.
 */
function useVisibleMarkers() {
  const result = useHealthMarkers();
  const {selection} = usePageFilters();
  const selectedProjects = new Set(selection.projects.filter(project => project !== -1));
  const markers = result.markers.filter(
    marker =>
      marker.source !== 'classifier' ||
      selectedProjects.size === 0 ||
      marker.projectId === null ||
      selectedProjects.has(marker.projectId)
  );
  return {...result, markers};
}

interface HealthMarkersProps {
  /**
   * The page's search, applied to every marker's rate.
   */
  query: string;
  /**
   * The marker sources shown; the platform defaults when empty.
   */
  sources: MarkerSource[];
  onSelectMarker?: (marker: HealthMarker) => void;
  selectedMarkerId?: string | null;
}

/**
 * The health markers as a row of readouts: the share of sessions each matches.
 * The platform defaults show first; custom markers and classifiers are behind
 * the marker filter. Clicking a readout charts it beside healthy sessions.
 */
export function HealthMarkers({
  query,
  sources,
  onSelectMarker,
  selectedMarkerId,
}: HealthMarkersProps) {
  const {markers: allMarkers, isPending, error} = useVisibleMarkers();
  const shownSources = new Set<MarkerSource>(sources.length ? sources : ['default']);
  const markers = allMarkers.filter(marker => shownSources.has(markerSource(marker)));
  const rateFields = markers.map(marker => markerRateField(marker.query));
  const {data: rates, isPending: ratesPending} = useSessionsAggregates({
    fields: rateFields,
    query,
    perPage: 1,
    enabled: markers.length > 0,
  });
  const ratesRow = rates?.data?.[0];

  if (isPending) {
    return <Placeholder height="72px" />;
  }
  if (error) {
    return <Text variant="danger">{t('Could not load the health markers.')}</Text>;
  }
  if (markers.length === 0) {
    return (
      <Text variant="muted" size="sm">
        {t('No health markers of this kind in these projects.')}
      </Text>
    );
  }

  return (
    <Grid
      columns="repeat(auto-fill, minmax(180px, 1fr))"
      gap="md"
      data-test-id="health-markers"
    >
      {markers.map(marker => {
        const rate = ratesRow?.[markerRateField(marker.query)];
        return (
          <MarkerReadout
            key={marker.id}
            marker={marker}
            rate={typeof rate === 'number' ? rate : null}
            isRateLoading={ratesPending}
            isSelected={selectedMarkerId === marker.id}
            onSelect={onSelectMarker ? () => onSelectMarker(marker) : undefined}
          />
        );
      })}
    </Grid>
  );
}

interface MarkerReadoutProps {
  isRateLoading: boolean;
  isSelected: boolean;
  marker: HealthMarker;
  rate: number | null;
  onSelect?: () => void;
}

function MarkerReadout({
  marker,
  rate,
  isRateLoading,
  isSelected,
  onSelect,
}: MarkerReadoutProps) {
  const {openModal} = useModal();
  const isAlerting = rate !== null && rate >= MARKER_ALERT_RATE;
  return (
    <Container
      padding="md lg"
      radius="md"
      borderColor={isSelected ? 'accent.vibrant' : 'primary'}
      background="primary"
      minWidth="0"
      data-test-id={`health-marker-${marker.id}`}
    >
      <Stack gap="xs">
        <Flex justify="between" align="center" gap="sm">
          <InfoText size="sm" variant="muted" bold title={marker.query}>
            {marker.name}
          </InfoText>
          <Flex gap="xs" align="center">
            <LocalRulesBadge model={marker.model} />
            <Button
              size="zero"
              variant="transparent"
              icon={<IconEdit size="xs" />}
              aria-label={
                marker.isDefault || marker.source === 'classifier'
                  ? t('View %s', marker.name)
                  : t('Edit %s', marker.name)
              }
              onClick={() =>
                openModal(props => <HealthMarkerEditor {...props} marker={marker} />)
              }
            />
          </Flex>
        </Flex>
        <Flex justify="between" align="baseline" gap="sm">
          <Text
            size="xl"
            bold
            tabular
            variant={isAlerting ? 'warning' : rate === null ? 'muted' : undefined}
            aria-label={t('%s rate', marker.name)}
          >
            {isRateLoading ? '…' : rate === null ? '—' : formatPercentage(rate)}
          </Text>
          {onSelect && (
            <Button size="zero" variant="link" onClick={onSelect}>
              {isSelected ? t('Charted') : t('Chart')}
            </Button>
          )}
        </Flex>
      </Stack>
    </Container>
  );
}

interface HealthMarkerFilterProps {
  onChange: (sources: MarkerSource[]) => void;
  sources: MarkerSource[];
}

/**
 * Which health markers the readouts show: the platform defaults, custom
 * markers and classifiers. Its menu also adds and edits markers.
 */
export function HealthMarkerFilter({sources, onChange}: HealthMarkerFilterProps) {
  const {markers} = useVisibleMarkers();
  const {openModal} = useModal();
  const value = sources.length ? sources : ['default' as const];
  const counts = new Map<MarkerSource, number>();
  for (const marker of markers) {
    const source = markerSource(marker);
    counts.set(source, (counts.get(source) ?? 0) + 1);
  }
  const options: Array<SelectOption<MarkerSource>> = MARKER_SOURCES.map(source => ({
    value: source,
    label: SOURCE_LABELS[source],
    trailingItems: <Tag variant="muted">{counts.get(source) ?? 0}</Tag>,
  }));

  return (
    <CompactSelect
      multiple
      menuTitle={t('Health markers')}
      options={options}
      value={value}
      onChange={selected => onChange(selected.map(option => option.value))}
      trigger={triggerProps => (
        <OverlayTrigger.Button {...triggerProps} prefix={t('Markers')}>
          {value.length === 1 ? SOURCE_LABELS[value[0]!] : t('%s kinds', value.length)}
        </OverlayTrigger.Button>
      )}
      menuFooter={({closeOverlay}) => (
        <MenuComponents.CTAButton
          icon={<IconAdd />}
          onClick={() => {
            closeOverlay();
            openModal(props => <HealthMarkerEditor {...props} />);
          }}
        >
          {t('Add Health Marker')}
        </MenuComponents.CTAButton>
      )}
    />
  );
}
