import styled from '@emotion/styled';
import {IconMail} from '@sentry/icons/mail';

import {EmptyMessage} from 'sentry/components/emptyMessage';
import {FluidHeight} from 'sentry/components/replays/layout/fluidHeight';
import {t} from 'sentry/locale';

export const FeedbackEmptyDetails = styled((props: any) => (
  <FluidHeight {...props}>
    <StyledEmptyMessage icon={<IconMail />}>
      {t('No feedback selected')}
    </StyledEmptyMessage>
  </FluidHeight>
))`
  display: grid;
  place-items: center;
`;

const StyledEmptyMessage = styled(EmptyMessage)`
  font-size: ${p => p.theme.font.size.xl};
`;
