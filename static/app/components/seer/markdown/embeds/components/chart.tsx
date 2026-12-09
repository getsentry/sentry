import {lazy} from 'react';

import {Text} from '@sentry/scraps/text';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {Placeholder} from 'sentry/components/placeholder';
import {
  defineSeerEmbed,
  type EmbedOutput,
} from 'sentry/components/seer/markdown/embeds/utils';

import {SeerEmbedBlock} from './seerEmbedBlock';

const LazyChartContent = lazy(() =>
  import('./chartContent').then(m => ({default: m.ChartContent}))
);

export function ChartContent(props: {data: EmbedOutput<'chart'>; showHeader?: boolean}) {
  return (
    <LazyLoad
      LazyComponent={LazyChartContent}
      loadingFallback={<Placeholder height="220px" />}
      {...props}
    />
  );
}

export const Chart = defineSeerEmbed({
  name: 'chart',
  render(data, level) {
    switch (level) {
      case 'markdown':
        // A plot has no text form; the heading names the data being cited.
        return data.subtitle ? `${data.title}: ${data.subtitle}` : data.title;
      case 'block':
      case 'inline':
        return (
          // No link out: the chart is drawn from data in the answer, so there
          // is no page in Sentry showing the same thing. The card's header band
          // takes the chart's title -- it has no second line for the subtitle,
          // which moves into the panel above the plot.
          // Left expanded, the card's default: a chart is the point of the
          // sentence that introduces it.
          <SeerEmbedBlock gap="sm" testId="seer-chart-embed" title={data.title}>
            {data.subtitle ? (
              <Text size="sm" variant="muted">
                {data.subtitle}
              </Text>
            ) : null}
            <ChartContent data={data} showHeader={false} />
          </SeerEmbedBlock>
        );
    }
  },
});
