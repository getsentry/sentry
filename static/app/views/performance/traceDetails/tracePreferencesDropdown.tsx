import {Fragment, useCallback, useMemo} from 'react';
import type {Placement} from '@floating-ui/react-dom';
import {IconSettings} from '@sentry/icons/settings';

import {
  CompactSelect,
  MenuComponents,
  type SelectOption,
} from '@sentry/scraps/compactSelect';
import {Container, Flex} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {useModal} from '@sentry/scraps/modal';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {StatusIndicator} from '@sentry/scraps/statusIndicator';
import {Text} from '@sentry/scraps/text';

import {t, tct, tn} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import {getAttributeValue} from 'sentry/utils/fields/getAttributeValue';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {OurLogKnownFieldKey} from 'sentry/views/explore/logs/types';

import type {TraceRootEventQueryResults} from './traceApi/useTraceRootEvent';
import {isTraceItemDetailsResponse} from './traceApi/utils';
import {hasClockDriftCorrectionFeature} from './traceModels/clockDriftCorrection';
import {traceAnalytics} from './traceAnalytics';
import {getCustomInstrumentationLink} from './traceConfigurations';
import {TraceShortcutsModal} from './traceShortcutsModal';

interface TracePreferencesDropdownProps {
  autogroup: boolean;
  clockDriftCorrection: boolean;
  clockDriftCorrectionCount: number;
  compressedTimeline: boolean;
  missingInstrumentation: boolean;
  onAutogroupChange: () => void;
  onClockDriftCorrectionChange: () => void;
  onCompressedTimelineChange: () => void;
  onMissingInstrumentationChange: () => void;
  rootEventResults: TraceRootEventQueryResults;
  /**
   * Placements Floating UI may fall back to when the default `bottom-start` would overflow the
   * menu's clipping container. `useOverlay` sets `flipAlignment: false`, so without this the
   * menu never re-aligns on its own. Pass a stable reference.
   */
  fallbackPlacements?: Placement[];
}

export function TracePreferencesDropdown(props: TracePreferencesDropdownProps) {
  const {openModal} = useModal();

  const organization = useOrganization();
  const {projects} = useProjects();

  const hasClockDriftCorrection = hasClockDriftCorrectionFeature(organization);
  // Clock drift correction is on by default, so only point users to it when it shifted spans
  const showClockDriftCorrectionIndicator =
    hasClockDriftCorrection && props.clockDriftCorrectionCount > 0;

  const traceProject = getTraceProject(projects, props.rootEventResults);
  const selectOptions: Array<SelectOption<string>> = [
    {
      label: t('Autogrouping'),
      value: 'autogroup',
      details: t(
        'Collapses 5 or more sibling spans with the same description or any spans with 2 or more descendants with the same operation.'
      ),
    },
    {
      label: t('No Instrumentation'),
      value: 'no-instrumentation',
      details: tct(
        'Shows when there is more than 100ms of unaccounted elapsed time between two spans.[link: Go to docs to instrument more.]',
        {link: <ExternalLink href={getCustomInstrumentationLink(traceProject)} />}
      ),
    },
    {
      label: t('Compressed Timeline'),
      value: 'compressed-timeline',
      details: t('Collapses long inactive gaps in the waterfall timeline.'),
    },
    ...(hasClockDriftCorrection
      ? [
          {
            label: (
              <Flex as="span" align="center" gap="sm">
                {t('Clock Drift Correction')}
                {showClockDriftCorrectionIndicator && (
                  <StatusIndicator
                    variant="accent"
                    animationIterationCount={0}
                    data-test-id="trace-preferences-clock-drift-correction-new-indicator"
                  />
                )}
              </Flex>
            ),
            textValue: t('Clock Drift Correction'),
            value: 'clock-drift-correction',
            details: (
              <Fragment>
                {t(
                  'Shifts server spans into the client requests that made them, when the clocks of the client and the server disagree.'
                )}
                {props.clockDriftCorrectionCount > 0 && (
                  <Fragment>
                    {' '}
                    <Text bold>
                      {tn(
                        'Adjusted %s span in this trace.',
                        'Adjusted %s spans in this trace.',
                        props.clockDriftCorrectionCount
                      )}
                    </Text>
                  </Fragment>
                )}
              </Fragment>
            ),
          },
        ]
      : []),
  ];

  const values = useMemo(() => {
    const value: string[] = [];
    if (props.autogroup) {
      value.push('autogroup');
    }
    if (props.missingInstrumentation) {
      value.push('no-instrumentation');
    }
    if (props.compressedTimeline) {
      value.push('compressed-timeline');
    }
    if (props.clockDriftCorrection) {
      value.push('clock-drift-correction');
    }
    return value;
  }, [
    props.autogroup,
    props.clockDriftCorrection,
    props.compressedTimeline,
    props.missingInstrumentation,
  ]);

  const fallbackPlacements = props.fallbackPlacements;
  const flipOptions = useMemo(
    () => (fallbackPlacements ? {fallbackPlacements} : undefined),
    [fallbackPlacements]
  );

  const onAutogroupChange = props.onAutogroupChange;
  const onMissingInstrumentationChange = props.onMissingInstrumentationChange;
  const onCompressedTimelineChange = props.onCompressedTimelineChange;
  const onClockDriftCorrectionChange = props.onClockDriftCorrectionChange;

  const onChange = useCallback(
    (newValues: Array<SelectOption<string>>) => {
      const newValuesArray = newValues.map(v => v.value);

      if (values.length < newValuesArray.length) {
        const newOption = newValuesArray.find(v => !values.includes(v));
        if (newOption === 'autogroup') {
          onAutogroupChange();
        }
        if (newOption === 'no-instrumentation') {
          onMissingInstrumentationChange();
        }
        if (newOption === 'compressed-timeline') {
          onCompressedTimelineChange();
        }
        if (newOption === 'clock-drift-correction') {
          onClockDriftCorrectionChange();
        }
      }

      if (values.length > newValuesArray.length) {
        const removedOption = values.find(v => !newValuesArray.includes(v));
        if (removedOption === 'autogroup') {
          onAutogroupChange();
        }
        if (removedOption === 'no-instrumentation') {
          onMissingInstrumentationChange();
        }
        if (removedOption === 'compressed-timeline') {
          onCompressedTimelineChange();
        }
        if (removedOption === 'clock-drift-correction') {
          onClockDriftCorrectionChange();
        }
      }
    },
    [
      values,
      onAutogroupChange,
      onClockDriftCorrectionChange,
      onCompressedTimelineChange,
      onMissingInstrumentationChange,
    ]
  );

  return (
    <CompactSelect
      multiple
      value={values}
      trigger={triggerProps => (
        <OverlayTrigger.IconButton
          {...triggerProps}
          size="xs"
          aria-label={t('Trace Preferences')}
          icon={
            // Anchors the dot to the icon, not to the corner of the button
            <Container position="relative" display="inline-flex">
              <IconSettings />
              {showClockDriftCorrectionIndicator && (
                <Container position="absolute" top="-5px" right="-5px">
                  {p => (
                    <StatusIndicator
                      {...p}
                      variant="accent"
                      animationIterationCount={0}
                      data-test-id="trace-preferences-new-indicator"
                    />
                  )}
                </Container>
              )}
            </Container>
          }
        />
      )}
      options={selectOptions}
      menuFooter={
        <MenuComponents.CTAButton
          onClick={() => {
            traceAnalytics.trackViewShortcuts(organization);
            openModal(p => <TraceShortcutsModal {...p} />);
          }}
        >
          {t('See Shortcuts')}
        </MenuComponents.CTAButton>
      }
      onChange={onChange}
      menuWidth={300}
      flipOptions={flipOptions}
    />
  );
}

function getTraceProject(
  projects: Project[],
  rootEventResults: TraceRootEventQueryResults
): Project | undefined {
  if (!rootEventResults.data) {
    return undefined;
  }

  if (isTraceItemDetailsResponse(rootEventResults.data)) {
    const attributes = rootEventResults.data.attributes;
    const projectId =
      OurLogKnownFieldKey.PROJECT_ID in attributes
        ? attributes[OurLogKnownFieldKey.PROJECT_ID]
        : getAttributeValue(attributes, 'project_id')?.toString();
    return projects.find(p => p.id === projectId);
  }

  const projectSlug = rootEventResults.data.projectSlug;
  return projects.find(p => p.slug === projectSlug);
}
