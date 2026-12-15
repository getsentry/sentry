import styled from '@emotion/styled';

import {Link, type LinkProps} from '@sentry/scraps/link';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {useReplayExists} from 'sentry/utils/replayCount/useReplayExists';

import type {TableDataRow} from './discoverQuery';

export function ViewReplayLink({
  children,
  replayId,
  to,
  start,
  end,
}: {
  children: React.ReactNode;
  replayId: TableDataRow[string];
  to: LinkProps['to'];
  end?: string;
  start?: string;
}) {
  const {replayExists} = useReplayExists({start, end});

  if (!replayId || !replayExists(String(replayId))) {
    return (
      <Tooltip
        title={t(
          'This replay may have been rate-limited, deleted, or not stored due to the error-based replay sampling rate.'
        )}
      >
        <EmptyValueContainer>{t('(missing)')}</EmptyValueContainer>
      </Tooltip>
    );
  }
  return (
    <Tooltip title={t('View Replay')}>
      <StyledLink to={to}>{children}</StyledLink>
    </Tooltip>
  );
}

const StyledLink = styled(Link)`
  & div {
    display: inline;
  }
`;

const EmptyValueContainer = styled('span')`
  color: ${p => p.theme.tokens.content.secondary};
`;
