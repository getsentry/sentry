import type {Theme} from '@emotion/react';
import styled from '@emotion/styled';

import {InfoTip} from '@sentry/scraps/info';
import {Flex, type FlexProps, Grid} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';

import {Panel} from './panels/panel';
import {TextOverflow} from './textOverflow';

type ScoreCardProps = {
  title: React.ReactNode;
  className?: string;
  help?: React.ReactNode;
  score?: React.ReactNode;
  trend?: React.ReactNode;
  trendStatus?: 'good' | 'bad';
};

export function ScoreCard({
  title,
  score,
  help,
  trend,
  trendStatus,
  className,
}: ScoreCardProps) {
  const displayScore = score ?? '\u2014';

  return (
    <ScorePanel className={className}>
      <Flex wrap="wrap" align="center" justify="between">
        <Grid
          display="inline-grid"
          align="center"
          gap="md"
          width="fit-content"
          flow="column"
        >
          <Title>{title}</Title>
          {help && (
            <InfoTip
              aria-label={t('Score details')}
              title={help}
              size="sm"
              position="top"
            />
          )}
        </Grid>
      </Flex>

      <ScoreWrapper>
        <Score>{displayScore}</Score>
        {defined(trend) && (
          <Trend trendStatus={trendStatus}>
            <TextOverflow>{trend}</TextOverflow>
          </Trend>
        )}
      </ScoreWrapper>
    </ScorePanel>
  );
}

function getTrendColor(p: TrendProps & {theme: Theme}) {
  switch (p.trendStatus) {
    case 'good':
      return p.theme.tokens.content.success;
    case 'bad':
      return p.theme.tokens.content.danger;
    default:
      return p.theme.tokens.content.secondary;
  }
}

export const ScorePanel = styled(Panel)`
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: ${p => p.theme.space.xl} ${p => p.theme.space['2xl']};
  min-height: 96px;
`;

export const Title = styled('div')`
  font-size: ${p => p.theme.font.size.lg};
  color: ${p => p.theme.tokens.content.primary};
  display: block;
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-weight: ${p => p.theme.font.weight.sans.medium};
`;

export const ScoreWrapper = styled((props: FlexProps) => {
  return <Flex align="baseline" maxWidth="100%" {...props} />;
})``;

export const Score = styled('span')`
  flex-shrink: 1;
  font-size: ${p => p.theme.font.size['3xl']};
  line-height: ${p => p.theme.font.lineHeight.compressed};
  color: ${p => p.theme.tokens.content.primary};
  white-space: nowrap;
`;

type TrendProps = {trendStatus: ScoreCardProps['trendStatus']};

export const Trend = styled('div')<TrendProps>`
  color: ${getTrendColor};
  margin-left: ${p => p.theme.space.md};
  line-height: ${p => p.theme.font.lineHeight.compressed};
  overflow: hidden;
`;
