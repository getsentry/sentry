import {useId} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconWarning} from '@sentry/icons/warning';
import {parseAsJson} from 'nuqs';
import {z} from 'zod';

import {InfoText} from '@sentry/scraps/info';
import {InputGroup} from '@sentry/scraps/input';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Radio} from '@sentry/scraps/radio';
import {Select} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';

import {CircleIndicator} from 'sentry/components/circleIndicator';
import type {Polarity} from 'sentry/components/percentChange';
import {t} from 'sentry/locale';
import {getThresholdUnitSelectOptions} from 'sentry/views/dashboards/utils';

import {NEGATIVE_POLARITY_COLOR_ORDER, POSITIVE_POLARITY_COLOR_ORDER} from './constants';

type ThresholdErrors = Partial<Record<ThresholdMaxKeys, string>>;

type ThresholdsStepProps = {
  onThresholdChange: (maxKey: ThresholdMaxKeys, value: string) => void;
  onUnitChange: (unit: string) => void;
  thresholdsConfig: ThresholdsConfig | null;
  dataType?: string;
  dataUnit?: string;
  errors?: ThresholdErrors;
  onPolarityChange?: (polarity: Polarity) => void;
  onThresholdTimeWindowChange?: (timeWindow: string | undefined) => void;
  preferredPolarity?: Polarity;
  showThresholdTimeWindow?: boolean;
  thresholdTimeWindowDisabled?: boolean;
};

type ThresholdInputProps = {
  'aria-label': string;
  disabled?: boolean;
  error?: string;
  placeholder?: string;
  value?: number | '';
};

type ThresholdRowProp = {
  color: string;
  maxInputProps: ThresholdInputProps;
  minInputProps: ThresholdInputProps;
  unitOptions: Array<{label: string; value: string}>;
  unitSelectProps: {'aria-label': string; value: string; disabled?: boolean};
  maxKey?: ThresholdMaxKeys;
  onThresholdChange?: (maxKey: ThresholdMaxKeys, value: string) => void;
  onUnitChange?: (unit: string) => void;
};

enum ThresholdMaxKeys {
  MAX_1 = 'max1',
  MAX_2 = 'max2',
}

type ThresholdMaxValues = Partial<Record<ThresholdMaxKeys, number | null>>;

export type ThresholdsConfig = {
  max_values: ThresholdMaxValues | undefined;
  preferredPolarity?: Polarity;
  timeWindow?: string | null;
  unit?: string | null;
};

const thresholdMaxValueSchema = z
  .union([z.number(), z.string().trim().nonempty().pipe(z.coerce.number())])
  .nullish();

const thresholdsConfigSchema = z.looseObject({
  max_values: z
    .looseObject({
      [ThresholdMaxKeys.MAX_1]: thresholdMaxValueSchema,
      [ThresholdMaxKeys.MAX_2]: thresholdMaxValueSchema,
    })
    .nullish()
    .transform(maxValues => maxValues ?? undefined),
  unit: z.string().nullish(),
  preferredPolarity: z.enum(['+', '-', '']).optional().catch(undefined),
  timeWindow: z.string().nullish(),
});

export const parseAsThresholds = parseAsJson<ThresholdsConfig>(
  thresholdsConfigSchema.parse
);

const WIDGET_INDICATOR_SIZE = 15;
const FIXED_THRESHOLD_TIME_WINDOW = 'fixed';
const THRESHOLD_TIME_WINDOW_OPTIONS = [
  {value: FIXED_THRESHOLD_TIME_WINDOW, label: t('Fixed')},
  {value: '1m', label: t('1 minute')},
  {value: '5m', label: t('5 minutes')},
  {value: '10m', label: t('10 minutes')},
  {value: '30m', label: t('30 minutes')},
  {value: '1h', label: t('1 hour')},
  {value: '3h', label: t('3 hours')},
  {value: '6h', label: t('6 hours')},
  {value: '12h', label: t('12 hours')},
  {value: '1d', label: t('1 day')},
];

function ThresholdInput({
  error,
  value,
  onChange,
  ...props
}: ThresholdInputProps & {onChange?: (value: string) => void}) {
  const errorId = useId();

  return (
    <Stack gap="xs" width="200px">
      <InputGroup>
        <InputGroup.Input
          {...props}
          type="number"
          value={value ?? ''}
          aria-invalid={!!error}
          aria-describedby={error ? errorId : undefined}
          onChange={e => onChange?.(e.target.value)}
        />
        {error ? (
          <InputGroup.TrailingItems>
            <IconWarning variant="danger" size="sm" />
          </InputGroup.TrailingItems>
        ) : null}
      </InputGroup>
      {error ? (
        <Text id={errorId} size="sm" variant="danger">
          {error}
        </Text>
      ) : null}
    </Stack>
  );
}

function ThresholdRow({
  color,
  minInputProps,
  maxInputProps,
  onThresholdChange,
  onUnitChange,
  maxKey,
  unitOptions,
  unitSelectProps,
}: ThresholdRowProp) {
  const handleChange = (val: string) => {
    if (onThresholdChange && maxKey) {
      onThresholdChange(maxKey, val);
    }
  };

  return (
    <Flex align="center" gap="xl">
      <CircleIndicator color={color} size={WIDGET_INDICATOR_SIZE} />
      <ThresholdInput {...minInputProps} disabled />
      {t('to')}
      <ThresholdInput {...maxInputProps} onChange={handleChange} />
      {unitOptions.length > 0 && (
        <Container minWidth="150px">
          <Select
            {...unitSelectProps}
            placeholder="--"
            options={unitOptions}
            onChange={option => onUnitChange?.(option.value)}
          />
        </Container>
      )}
    </Flex>
  );
}

export function Thresholds({
  thresholdsConfig,
  onThresholdChange,
  onUnitChange,
  errors,
  dataType = '',
  dataUnit = '',
  preferredPolarity = '-',
  onPolarityChange,
  onThresholdTimeWindowChange,
  showThresholdTimeWindow = false,
  thresholdTimeWindowDisabled = false,
}: ThresholdsStepProps) {
  const theme = useTheme();
  const thresholdTimeWindowId = useId();
  const maxOneValue = thresholdsConfig?.max_values?.[ThresholdMaxKeys.MAX_1] ?? '';
  const maxTwoValue = thresholdsConfig?.max_values?.[ThresholdMaxKeys.MAX_2] ?? '';
  const unit = thresholdsConfig?.unit ?? dataUnit;
  const unitOptions = getThresholdUnitSelectOptions(dataType);
  const thresholdTimeWindow = thresholdsConfig?.timeWindow ?? FIXED_THRESHOLD_TIME_WINDOW;
  const thresholdTimeWindowOptions = THRESHOLD_TIME_WINDOW_OPTIONS.some(
    option => option.value === thresholdTimeWindow
  )
    ? THRESHOLD_TIME_WINDOW_OPTIONS
    : [
        ...THRESHOLD_TIME_WINDOW_OPTIONS,
        {value: thresholdTimeWindow, label: thresholdTimeWindow},
      ];

  const isHigherBetter = preferredPolarity === '+';

  const rowColors = isHigherBetter
    ? POSITIVE_POLARITY_COLOR_ORDER
    : NEGATIVE_POLARITY_COLOR_ORDER;

  const bottomColor = theme.colors[rowColors[0]];
  const middleColor = theme.colors[rowColors[1]];
  const topColor = theme.colors[rowColors[2]];

  const thresholdRowProps: ThresholdRowProp[] = [
    {
      maxKey: ThresholdMaxKeys.MAX_1,
      minInputProps: {value: 0, 'aria-label': t('First Minimum')},
      maxInputProps: {
        value: maxOneValue,
        'aria-label': t('First Maximum'),
        error: errors?.max1,
      },
      color: bottomColor,
      unitOptions,
      unitSelectProps: {'aria-label': t('First Unit'), value: unit},
    },
    {
      maxKey: ThresholdMaxKeys.MAX_2,
      minInputProps: {value: maxOneValue, 'aria-label': t('Second Minimum')},
      maxInputProps: {
        value: maxTwoValue,
        'aria-label': t('Second Maximum'),
        error: errors?.max2,
      },
      color: middleColor,
      unitOptions,
      unitSelectProps: {'aria-label': t('Second Unit'), value: unit, disabled: true},
    },
    {
      minInputProps: {value: maxTwoValue, 'aria-label': t('Third Minimum')},
      maxInputProps: {
        disabled: true,
        placeholder: t('No max'),
        'aria-label': t('Third Maximum'),
      },
      color: topColor,
      unitOptions,
      unitSelectProps: {'aria-label': t('Third Unit'), value: unit, disabled: true},
    },
  ];

  return (
    <Stack gap="xl" paddingTop="md">
      <Flex role="radiogroup" aria-label={t('Preferred polarity')} gap="2xl">
        <Flex as="label" gap="sm" align="center" margin="0">
          <Radio
            name="preferredPolarity"
            checked={preferredPolarity !== '+'}
            onChange={() => onPolarityChange?.('-')}
          />
          <Text bold={false}>{t('Lower is better')}</Text>
        </Flex>
        <Flex as="label" gap="sm" align="center" margin="0">
          <Radio
            name="preferredPolarity"
            checked={preferredPolarity === '+'}
            onChange={() => onPolarityChange?.('+')}
          />
          <Text bold={false}>{t('Higher is better')}</Text>
        </Flex>
      </Flex>
      {showThresholdTimeWindow && (
        <Stack gap="md" width="200px">
          <Text as="label" htmlFor={thresholdTimeWindowId} bold={false}>
            <InfoText
              title={t(
                'Threshold values are defined for this interval and scale to match the dashboard interval.'
              )}
            >
              {t('Interval')}
            </InfoText>
          </Text>
          <Select
            id={thresholdTimeWindowId}
            value={thresholdTimeWindow}
            disabled={thresholdTimeWindowDisabled}
            options={thresholdTimeWindowOptions}
            onChange={option =>
              onThresholdTimeWindowChange?.(
                option.value === FIXED_THRESHOLD_TIME_WINDOW ? undefined : option.value
              )
            }
          />
        </Stack>
      )}
      {thresholdRowProps.map((props, index) => (
        <ThresholdRow
          {...props}
          onThresholdChange={onThresholdChange}
          onUnitChange={onUnitChange}
          key={index}
        />
      ))}
    </Stack>
  );
}

export const HighlightedText = styled('span')`
  font-family: ${p => p.theme.font.family.mono};
  color: ${p => p.theme.colors.pink400};
`;
