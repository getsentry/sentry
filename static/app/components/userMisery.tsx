import {useTheme} from '@emotion/react';

import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';

import {ScoreBar} from './scoreBar';

type Props = {
  barHeight: number;
  bars: number;
  miserableUsers: number | undefined;
  miseryLimit: number | undefined;
  totalUsers: number | undefined;
  userMisery: number;
};

export function UserMisery(props: Props) {
  const theme = useTheme();
  const colors = theme.chart.getColorPalette(0);
  const {bars, barHeight, userMisery, miseryLimit, totalUsers, miserableUsers} = props;
  // User Misery will always be > 0 because of the maximum a posteriori estimate
  // and below 5% will always be an overestimation of the actual proportion
  // of miserable to total unique users. We are going to visualize it as
  // 0 User Misery while still preserving the actual value for sorting purposes.
  const adjustedMisery = userMisery > 0.05 ? userMisery : 0;

  const palette = Array.from<string>({length: bars}).fill(colors[0]);
  const score = Math.round(adjustedMisery * palette.length);

  let title: string;
  if (defined(miserableUsers) && defined(totalUsers) && defined(miseryLimit)) {
    title = t(
      '%(miserableUsers)s out of %(totalUsers)s unique users waited more than %(duration)sms (4x the response time threshold)',
      {miserableUsers, totalUsers, duration: 4 * miseryLimit}
    );
  } else if (defined(miseryLimit)) {
    title = t(
      'User Misery score is %(userMisery)s, representing users who waited more than %(duration)sms (4x the response time threshold)',
      {duration: 4 * miseryLimit, userMisery: userMisery.toFixed(3)}
    );
  } else if (defined(miserableUsers) && defined(totalUsers)) {
    title = t(
      'User Misery score is %(userMisery)s, meaning %(miserableUsers)s out of %(totalUsers)s unique users had a miserable experience.',
      {miserableUsers, totalUsers, userMisery: userMisery.toFixed(3)}
    );
  } else {
    title = t('User Misery score is %s.', userMisery.toFixed(3));
  }

  return (
    <Tooltip title={title} containerDisplayMode="block">
      <ScoreBar
        size={barHeight}
        score={score}
        palette={palette}
        radius={0}
        data-test-id={`score-bar-${score}`}
      />
    </Tooltip>
  );
}
