import type {ReactNode} from 'react';
import {Fragment} from 'react';
import styled from '@emotion/styled';
import {Toaster} from 'sonner';

import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import {useRegisterOverlayHost} from '../overlayHosts';

import {DEFAULT_TOAST_DURATION} from './types';

const StyledToaster = styled(Toaster)`
  &[data-sonner-toaster] {
    z-index: ${p => p.theme.zIndex.toast};
    width: auto;
  }

  &[data-sonner-toaster] [data-sonner-toast] {
    width: min(400px, calc(100vw - 60px));
  }

  /* Sonner hides overflow toasts with opacity and pointer-events, which leaves
   * them in the accessibility tree and tab order. */
  &[data-sonner-toaster] [data-sonner-toast][data-visible='false'] {
    visibility: hidden;
  }
`;

export function ToastProvider({children}: {children?: ReactNode}) {
  useRegisterOverlayHost('ToastProvider');
  const {t} = useTranslation();

  return (
    <Fragment>
      {children}
      <StyledToaster
        position="bottom-right"
        offset={{
          bottom: 'max(30px, var(--safe-area-bottom, 0px))',
          right:
            'calc(max(30px, var(--safe-area-right, 0px)) + var(--scrollbar-size, 0px))',
        }}
        duration={DEFAULT_TOAST_DURATION}
        gap={12}
        visibleToasts={3}
        containerAriaLabel={t('Notifications')}
      />
    </Fragment>
  );
}
