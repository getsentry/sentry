import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconClose} from '@sentry/icons/close';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {ExternalLink} from '@sentry/scraps/link';

import {t} from 'sentry/locale';

import type {StoredGlobalAlert} from './globalAlerts';

type Props = {alert: StoredGlobalAlert; onClose: () => void; system: boolean};

export function AlertMessage({alert, onClose, system}: Props) {
  const theme = useTheme();

  return (
    <Alert
      variant={alert.variant}
      system={system}
      // The banner's background paints under its borders, so these keep its color
      // under the notch. The banner's own padding counts toward the inset, which
      // lines its icon and close button up with the header below.
      style={{
        borderLeft: `max(0px, var(--safe-area-left, 0px) - ${theme.space.lg}) solid transparent`,
        borderRight: `max(0px, var(--safe-area-right, 0px) - ${theme.space.lg}) solid transparent`,
      }}
      trailingItems={
        <StyledCloseButton
          icon={<IconClose size="sm" />}
          aria-label={t('Close')}
          onClick={onClose}
          size="zero"
          variant="transparent"
        />
      }
    >
      {alert.url ? (
        <ExternalLink href={alert.url}>{alert.message}</ExternalLink>
      ) : (
        alert.message
      )}
    </Alert>
  );
}

const StyledCloseButton = styled(Button)`
  /* Cancel the button's own padding so the X itself meets the banner's edge. */
  margin-right: -${p => p.theme.space.sm};
  background-color: transparent;
  transition: opacity 0.1s linear;

  &:hover,
  &:focus {
    background-color: transparent;
    opacity: 1;
  }
`;
