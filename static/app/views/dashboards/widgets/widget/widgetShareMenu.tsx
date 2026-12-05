import {useMatches} from 'react-router';
import {IconUpload} from '@sentry/icons/upload';

import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {useResolvedTheme} from '@sentry/scraps/theme';
import {toast} from '@sentry/scraps/toast';

import {
  canCopyChartAsImage,
  copyChartAsImage,
} from 'sentry/components/charts/copyChartAsImage';
import {t} from 'sentry/locale';
import type {ReactEchartsRef} from 'sentry/types/echarts';
import {trackAnalytics} from 'sentry/utils/analytics';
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

  const handleCopyAsImage = () => {
    const chart = chartRef.current?.getEchartsInstance();
    if (!chart || chart.isDisposed()) {
      toast.error(t('This chart is still loading'));
      return;
    }

    copyChartAsImage(chart, {
      backgroundColor: theme.tokens.background.primary,
      title: title
        ? {
            text: title,
            color: theme.tokens.content.primary,
            font: `${theme.font.weight.sans.medium} ${theme.font.size.md} ${theme.font.family.sans}`,
          }
        : undefined,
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

  return (
    <DropdownMenu
      trigger={triggerProps => (
        <OverlayTrigger.IconButton
          {...triggerProps}
          aria-label={t('Share chart')}
          size="xs"
          variant="transparent"
          icon={<IconUpload />}
        />
      )}
      position="bottom-end"
      items={[
        {
          key: 'copy-as-image',
          label: t('Copy as image'),
          disabled: !canCopy,
          tooltip: canCopy
            ? undefined
            : t('Your browser does not support copying images'),
          onAction: handleCopyAsImage,
        },
      ]}
    />
  );
}
