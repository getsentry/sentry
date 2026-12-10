import {useState} from 'react';
import {useMatches} from 'react-router';
import {IconUpload} from '@sentry/icons/upload';

import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {useResolvedTheme} from '@sentry/scraps/theme';
import {toast} from '@sentry/scraps/toast';

import {
  canCopyChartAsImage,
  copyChartAsImage,
  getChartImageLegend,
} from 'sentry/components/charts/copyChartAsImage';
import {t} from 'sentry/locale';
import type {ReactEchartsRef} from 'sentry/types/echarts';
import {trackAnalytics} from 'sentry/utils/analytics';
import {defined} from 'sentry/utils/defined';
import {getRouteStringFromRoutes} from 'sentry/utils/getRouteStringFromRoutes';
import {useOrganization} from 'sentry/utils/useOrganization';

interface WidgetShareMenuProps {
  chartRef: React.RefObject<ReactEchartsRef | null>;
  /**
   * Drawn above the chart in the copied image
   */
  title?: string;
}

export function WidgetShareMenu({chartRef, title}: WidgetShareMenuProps) {
  // Canvas can't resolve CSS variables, so the colors must be literal values
  const theme = useResolvedTheme();
  const organization = useOrganization({allowNull: true});
  const matches = useMatches();

  // Charts in an error or empty state don't render, so there's nothing to copy.
  // Refs don't re-render, so check when the menu opens.
  const [hasChart, setHasChart] = useState(true);

  const getChart = () => {
    const chart = chartRef.current?.getEchartsInstance();
    return chart && !chart.isDisposed() ? chart : null;
  };

  const handleCopyAsImage = () => {
    const chart = getChart();
    if (!chart) {
      toast.error(t('There is no chart to copy'));
      return;
    }

    const textFont = (weight: number, size: string) =>
      `${weight} ${size} ${theme.font.family.sans}`;

    copyChartAsImage(chart, {
      backgroundColor: theme.tokens.background.primary,
      title: title
        ? {
            text: title,
            color: theme.tokens.content.primary,
            font: textFont(theme.font.weight.sans.medium, theme.font.size.md),
          }
        : undefined,
      legend: {
        items: getChartImageLegend(chart),
        color: theme.tokens.content.primary,
        secondaryColor: theme.tokens.content.secondary,
        font: textFont(theme.font.weight.sans.regular, theme.font.size.xs),
      },
    })
      .then(() => {
        toast.success(t('Copied chart to clipboard'));
        trackAnalytics('chart.copied_as_image', {
          organization,
          path: getRouteStringFromRoutes({matches}),
        });
      })
      .catch(() => {
        toast.error(t('Could not copy the chart'));
      });
  };

  const canCopy = canCopyChartAsImage();
  let disabledReason: string | undefined;
  if (!canCopy) {
    disabledReason = t('Your browser does not support copying images');
  } else if (!hasChart) {
    disabledReason = t('There is no chart to copy');
  }

  return (
    <DropdownMenu
      trigger={triggerProps => (
        <OverlayTrigger.IconButton
          {...triggerProps}
          aria-label={t('Share chart')}
          tooltipProps={{title: t('Share chart')}}
          size="xs"
          variant="transparent"
          icon={<IconUpload />}
        />
      )}
      position="bottom-end"
      onOpenChange={isOpen => {
        if (isOpen) {
          setHasChart(getChart() !== null);
        }
      }}
      items={[
        {
          key: 'copy-as-image',
          label: t('Copy as image'),
          disabled: defined(disabledReason),
          tooltip: disabledReason,
          onAction: handleCopyAsImage,
        },
      ]}
    />
  );
}
