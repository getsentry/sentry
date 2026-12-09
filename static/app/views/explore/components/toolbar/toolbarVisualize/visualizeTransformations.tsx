import {IconAdd} from '@sentry/icons/add';
import {IconDelete} from '@sentry/icons/delete';
import {IconSettings} from '@sentry/icons/settings';

import {Button} from '@sentry/scraps/button';
import {CompactSelect, type SelectOption} from '@sentry/scraps/compactSelect';
import {InfoTip} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';
import type {FormSize, SpaceSize} from '@sentry/scraps/theme';

import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {
  exploreAnalyticsEventMap,
  type ExploreAnalyticsEventParameters,
  type TransformationAnalyticsSource,
} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import {parseFunction} from 'sentry/utils/discover/fields';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {TraceItemDataset} from 'sentry/views/explore/types';

type FillMethod = 'zero' | 'locf' | 'linear';
type SmoothMethod = 'sma' | 'ema' | 'asap';
type TransformationLayout = 'stacked' | 'inline';
type Transformation =
  | {kind: 'fill'; method: FillMethod}
  | {kind: 'smooth'; method: 'sma'; window: number}
  | {kind: 'smooth'; method: 'ema'; window: number; factor?: number}
  | {kind: 'smooth'; method: 'asap'; window?: number};

const KIND_OPTIONS: Array<SelectOption<Transformation['kind']>> = [
  {
    value: 'fill',
    label: t('Fill'),
    details: t('Fill gaps in the chart, for example with zero or the last known value.'),
  },
  {
    value: 'smooth',
    label: t('Smooth'),
    details: t('Average chart values over time to make trends easier to see.'),
  },
];
const FILL_OPTIONS = [
  {value: 'zero', label: t('Zero'), details: t('Shows 0 wherever a value is missing.')},
  {
    value: 'locf',
    label: t('LOCF'),
    details: t(
      'Last observation carried forward. Repeats the last known value until a new one appears.'
    ),
  },
  {
    value: 'linear',
    label: t('Linear'),
    details: t(
      'Fills gaps along a straight line between known values. Gaps at either end stay empty.'
    ),
  },
] satisfies Array<SelectOption<FillMethod>>;
const SMOOTH_OPTIONS = [
  {
    value: 'sma',
    label: t('SMA'),
    details: t(
      'Simple moving average. Averages the current and preceding values in the window with equal weight.'
    ),
  },
  {
    value: 'ema',
    label: t('EMA'),
    details: t(
      'Exponential moving average. Blends each new value with the previous average, so older values have less influence.'
    ),
  },
  {
    value: 'asap',
    label: t('ASAP'),
    details: t(
      'Compares moving averages between gaps to find a window that reduces noise while keeping spikes and dips visible.'
    ),
  },
] satisfies Array<SelectOption<SmoothMethod>>;
const WINDOW_SETTINGS = {
  sma: {
    label: t('Window Size'),
    description: t(
      'A window of 3 averages values in the current time bucket and the two before it. Larger windows smooth out more variation.'
    ),
  },
  ema: {
    label: t('Window Size'),
    description: t(
      'A larger window gives each new value less weight. This setting applies when Smoothing Weight is Auto.'
    ),
  },
  asap: {
    label: t('Max Window Size'),
    description: t(
      'The largest number of time buckets that ASAP can average. Auto uses one fifth of each stretch of data without gaps, rounded down.'
    ),
  },
} satisfies Record<SmoothMethod, {description: string; label: string}>;
const WINDOW_OPTIONS = Array.from({length: 10}, (_, index) => ({
  value: index + 1,
  label: String(index + 1),
}));
const FACTOR_OPTIONS = [0.05, 0.25, 0.5, 0.75, 1].map(value => ({
  value,
  label: `${value * 100}%`,
}));

function parseTransformation(raw: string): Transformation | null {
  const parsedFunction = parseFunction(raw);
  if (
    !parsedFunction ||
    !KIND_OPTIONS.some(option => option.value === parsedFunction.name)
  ) {
    return null;
  }
  const args = parsedFunction.arguments;
  const method = args[0];
  if (parsedFunction.name === 'fill') {
    const option = FILL_OPTIONS.find(candidate => candidate.value === method);
    return args.length === 1 && option ? {kind: 'fill', method: option.value} : null;
  }
  if (method === 'asap' && args.length === 1) {
    return {kind: 'smooth', method};
  }
  const smoothingWindow = Number(args[1]);
  if (!WINDOW_OPTIONS.some(option => option.value === smoothingWindow)) {
    return null;
  }
  if ((method === 'sma' || method === 'asap') && args.length === 2) {
    return {kind: 'smooth', method, window: smoothingWindow};
  }
  if (method === 'ema') {
    if (args.length === 2) {
      return {kind: 'smooth', method, window: smoothingWindow};
    }
    const factor = Number(args[2]);
    if (args.length === 3 && FACTOR_OPTIONS.some(option => option.value === factor)) {
      return {kind: 'smooth', method, window: smoothingWindow, factor};
    }
  }
  return null;
}

function formatTransformation(value: Transformation): string {
  if (value.kind === 'fill') {
    return `fill(${value.method})`;
  }
  const args: Array<string | number> = [value.method];
  if (value.window !== undefined) {
    args.push(value.window);
  }
  if (value.method === 'ema' && value.factor !== undefined) {
    args.push(value.factor);
  }
  return `smooth(${args.join(',')})`;
}

type SmoothTransformation = Extract<Transformation, {kind: 'smooth'}>;

const SMOOTH_DEFAULTS: Record<SmoothMethod, SmoothTransformation> = {
  sma: {kind: 'smooth', method: 'sma', window: 3},
  ema: {kind: 'smooth', method: 'ema', window: 10},
  asap: {kind: 'smooth', method: 'asap'},
};

interface Props {
  onChange: (transformations: readonly string[]) => void;
  traceItemDataset:
    | TraceItemDataset.SPANS
    | TraceItemDataset.LOGS
    | TraceItemDataset.TRACEMETRICS;
  transformations: readonly string[];
  analyticsSource?: TransformationAnalyticsSource;
}

interface TransformationRowsProps extends Props {
  gap?: SpaceSize;
  layout?: TransformationLayout;
  size?: FormSize;
}

export function VisualizeTransformationRows({
  transformations,
  onChange,
  traceItemDataset,
  gap = 'sm',
  layout = 'stacked',
  size = 'md',
  analyticsSource = 'explore',
}: TransformationRowsProps) {
  const organization = useOrganization();

  return transformations.length ? (
    <Stack gap={gap}>
      {transformations.map((raw, index) => {
        const transformation = parseTransformation(raw);
        return (
          <TransformationRow
            key={`${parseFunction(raw)?.name ?? 'unsupported'}-${index}`}
            transformation={transformation}
            index={index}
            traceItemDataset={traceItemDataset}
            analyticsSource={analyticsSource}
            layout={layout}
            size={size}
            onChange={value =>
              onChange(transformations.toSpliced(index, 1, formatTransformation(value)))
            }
            onRemove={() => onChange(transformations.toSpliced(index, 1))}
            onTypeChange={kind => {
              if (!transformation || kind === transformation.kind) {
                return;
              }
              const analyticsParams = {
                organization,
                source: analyticsSource,
                traceItemDataset,
                transformation_index: index,
              };
              const otherIndex = transformations.findIndex(
                (candidate, candidateIndex) =>
                  candidateIndex !== index && parseFunction(candidate)?.name === kind
              );
              const otherTransformation = transformations[otherIndex];
              if (otherTransformation !== undefined) {
                trackAnalytics('explore.visualize.transformation.reordered', {
                  ...analyticsParams,
                  transformation_type: transformation.kind,
                  target_type: kind,
                  target_index: otherIndex,
                });
                onChange(
                  transformations
                    .toSpliced(index, 1, otherTransformation)
                    .toSpliced(otherIndex, 1, raw)
                );
                return;
              }
              trackAnalytics('explore.visualize.transformation.type_changed', {
                ...analyticsParams,
                previous_type: transformation.kind,
                transformation_type: kind,
              });
              onChange(
                transformations.toSpliced(
                  index,
                  1,
                  formatTransformation(
                    kind === 'fill' ? {kind: 'fill', method: 'zero'} : SMOOTH_DEFAULTS.sma
                  )
                )
              );
            }}
          />
        );
      })}
    </Stack>
  ) : null;
}

interface AddTransformationButtonProps extends Props {
  disabled?: boolean;
  iconOnly?: boolean;
  variant?: 'transparent' | 'link';
}

export function AddTransformationButton({
  transformations,
  onChange,
  traceItemDataset,
  disabled = false,
  iconOnly = false,
  analyticsSource = 'explore',
  variant = 'transparent',
}: AddTransformationButtonProps) {
  const organization = useOrganization();
  const kindOptions = KIND_OPTIONS.map(option => ({
    ...option,
    disabled: transformations.some(raw => parseFunction(raw)?.name === option.value),
  }));

  return (
    <CompactSelect
      options={kindOptions}
      menuWidth={320}
      disabled={disabled || transformations.length >= KIND_OPTIONS.length}
      value={undefined}
      trigger={props =>
        iconOnly ? (
          <OverlayTrigger.IconButton
            {...props}
            variant="transparent"
            size="zero"
            icon={<IconSettings />}
            aria-label={t('Add Transformation')}
            tooltipProps={{title: t('Add Transformation')}}
          />
        ) : (
          <OverlayTrigger.Button
            {...props}
            variant={variant}
            size={variant === 'transparent' ? 'zero' : 'md'}
            icon={<IconAdd />}
          >
            {t('Add Transformation')}
          </OverlayTrigger.Button>
        )
      }
      onChange={({value}) => {
        trackAnalytics('explore.visualize.transformation.added', {
          organization,
          source: analyticsSource,
          traceItemDataset,
          transformation_index: transformations.length,
          transformation_type: value,
        });
        onChange([
          ...transformations,
          formatTransformation(
            value === 'fill' ? {kind: 'fill', method: 'zero'} : SMOOTH_DEFAULTS.sma
          ),
        ]);
      }}
    />
  );
}

interface TransformationRowProps {
  analyticsSource: TransformationAnalyticsSource;
  index: number;
  layout: TransformationLayout;
  onChange: (value: Transformation) => void;
  onRemove: () => void;
  onTypeChange: (kind: Transformation['kind']) => void;
  size: FormSize;
  traceItemDataset: Props['traceItemDataset'];
  transformation: Transformation | null;
}

function TransformationRow({
  analyticsSource,
  index,
  layout,
  onChange,
  onRemove,
  onTypeChange,
  size,
  traceItemDataset,
  transformation,
}: TransformationRowProps) {
  const organization = useOrganization();
  const analyticsParams = {
    source: analyticsSource,
    traceItemDataset,
    transformation_index: index,
  };
  const removalAnalyticsParams = {
    ...analyticsParams,
    transformation_type: transformation?.kind ?? 'unsupported',
  } satisfies Omit<
    ExploreAnalyticsEventParameters['explore.visualize.transformation.removed'],
    'organization'
  >;
  return (
    <Stack role="group" aria-label={t('Transformation %s', index + 1)} gap="sm">
      <Flex align="center" gap="md">
        <Button
          variant="transparent"
          size="zero"
          icon={<IconDelete size="sm" />}
          aria-label={t('Remove transformation')}
          analyticsEventKey="explore.visualize.transformation.removed"
          analyticsEventName={
            exploreAnalyticsEventMap['explore.visualize.transformation.removed']
          }
          analyticsParams={removalAnalyticsParams}
          onClick={onRemove}
        />
        <Flex align="center" gap="md" wrap="wrap" minWidth="0">
          {transformation ? (
            <PageFilterBar condensed size={size}>
              <CompactSelect
                size={size}
                options={KIND_OPTIONS}
                menuWidth={320}
                value={transformation.kind}
                trigger={props => (
                  <OverlayTrigger.Button
                    {...props}
                    aria-label={t('Transformation type')}
                  />
                )}
                onChange={({value}) => onTypeChange(value)}
              />
              {transformation.kind === 'fill' ? (
                <CompactSelect
                  size={size}
                  options={FILL_OPTIONS}
                  menuWidth={320}
                  value={transformation.method}
                  trigger={(props, isOpen) => (
                    <OverlayTrigger.Button
                      {...props}
                      aria-label={t('Fill method')}
                      tooltipProps={{
                        title: FILL_OPTIONS.find(
                          ({value}) => value === transformation.method
                        )?.details,
                        disabled: isOpen,
                      }}
                    />
                  )}
                  onChange={({value}) => {
                    if (value !== transformation.method) {
                      trackAnalytics('explore.visualize.transformation.method_changed', {
                        organization,
                        ...analyticsParams,
                        transformation_type: 'fill',
                        method: value,
                      });
                    }
                    onChange({...transformation, method: value});
                  }}
                />
              ) : (
                <CompactSelect
                  size={size}
                  options={SMOOTH_OPTIONS}
                  menuWidth={320}
                  value={transformation.method}
                  trigger={(props, isOpen) => (
                    <OverlayTrigger.Button
                      {...props}
                      aria-label={t('Smoothing method')}
                      tooltipProps={{
                        title: SMOOTH_OPTIONS.find(
                          ({value}) => value === transformation.method
                        )?.details,
                        disabled: isOpen,
                      }}
                    />
                  )}
                  onChange={({value}) => {
                    if (value !== transformation.method) {
                      trackAnalytics('explore.visualize.transformation.method_changed', {
                        organization,
                        ...analyticsParams,
                        transformation_type: 'smooth',
                        method: value,
                      });
                      onChange(
                        value === 'asap' || transformation.method === 'asap'
                          ? SMOOTH_DEFAULTS[value]
                          : {...SMOOTH_DEFAULTS[value], window: transformation.window}
                      );
                    }
                  }}
                />
              )}
            </PageFilterBar>
          ) : (
            <Text size="sm">{t('Unsupported transformation')}</Text>
          )}
          {layout === 'inline' && transformation?.kind === 'smooth' ? (
            <SmoothingSettings
              transformation={transformation}
              analyticsSource={analyticsSource}
              index={index}
              traceItemDataset={traceItemDataset}
              layout={layout}
              size={size}
              onChange={onChange}
            />
          ) : null}
        </Flex>
      </Flex>
      {layout === 'stacked' && transformation?.kind === 'smooth' ? (
        <SmoothingSettings
          transformation={transformation}
          analyticsSource={analyticsSource}
          index={index}
          traceItemDataset={traceItemDataset}
          layout={layout}
          size={size}
          onChange={onChange}
        />
      ) : null}
    </Stack>
  );
}

interface SmoothingSettingsProps {
  analyticsSource: TransformationAnalyticsSource;
  index: number;
  layout: TransformationLayout;
  onChange: (value: SmoothTransformation) => void;
  size: FormSize;
  traceItemDataset: Props['traceItemDataset'];
  transformation: SmoothTransformation;
}

function SmoothingSettings({
  analyticsSource,
  index,
  layout,
  onChange,
  size,
  traceItemDataset,
  transformation,
}: SmoothingSettingsProps) {
  const organization = useOrganization();
  const analyticsParams = {
    source: analyticsSource,
    traceItemDataset,
    transformation_index: index,
  };
  const windowSetting = WINDOW_SETTINGS[transformation.method];
  const windowDisabledReason =
    transformation.method === 'ema' && transformation.factor !== undefined
      ? t(
          'A manual Smoothing Weight overrides Window Size. Clear the weight to return to Auto.'
        )
      : undefined;
  return (
    <Flex gap="md" wrap="wrap">
      <Flex
        direction={layout === 'inline' ? 'row' : 'column'}
        align={layout === 'inline' ? 'center' : 'stretch'}
        gap="xs"
      >
        <Flex align="center" gap="xs">
          <Text size="sm" wrap="nowrap">
            {windowSetting.label}
          </Text>
          <InfoTip size="xs" title={windowSetting.description} />
        </Flex>
        <CompactSelect
          size={size}
          options={WINDOW_OPTIONS}
          value={transformation.window}
          clearable={transformation.method === 'asap'}
          multiple={false}
          disabled={windowDisabledReason !== undefined}
          trigger={props => (
            <OverlayTrigger.Button
              {...props}
              aria-label={windowSetting.label}
              onKeyDown={windowDisabledReason ? undefined : props.onKeyDown}
              tooltipProps={{title: windowDisabledReason}}
            >
              {transformation.window === undefined ? t('Auto') : props.children}
            </OverlayTrigger.Button>
          )}
          onChange={(option: SelectOption<number> | undefined) => {
            const smoothingWindow = option?.value;
            if (smoothingWindow !== transformation.window) {
              trackAnalytics('explore.visualize.transformation.window_changed', {
                organization,
                ...analyticsParams,
                method: transformation.method,
                window: smoothingWindow ?? null,
              });
            }
            if (transformation.method === 'asap') {
              onChange({...transformation, window: smoothingWindow});
            } else if (smoothingWindow !== undefined) {
              onChange({...transformation, window: smoothingWindow});
            }
          }}
        />
      </Flex>
      {transformation.method === 'ema' && (
        <Flex
          direction={layout === 'inline' ? 'row' : 'column'}
          align={layout === 'inline' ? 'center' : 'stretch'}
          gap="xs"
        >
          <Flex align="center" gap="xs">
            <Text size="sm" wrap="nowrap">
              {t('Smoothing Weight')}
            </Text>
            <InfoTip
              size="xs"
              title={t(
                'The share of each new average that comes from the current value. Auto uses Window Size to set the weight.'
              )}
            />
          </Flex>
          <CompactSelect
            size={size}
            options={FACTOR_OPTIONS}
            value={transformation.factor}
            clearable
            trigger={props => (
              <OverlayTrigger.Button {...props} aria-label={t('Smoothing Weight')}>
                {transformation.factor === undefined ? t('Auto') : props.children}
              </OverlayTrigger.Button>
            )}
            onChange={option => {
              const factor = option?.value;
              if (factor !== transformation.factor) {
                trackAnalytics('explore.visualize.transformation.factor_changed', {
                  organization,
                  ...analyticsParams,
                  factor: factor ?? null,
                });
              }
              onChange({...transformation, factor});
            }}
          />
        </Flex>
      )}
    </Flex>
  );
}
