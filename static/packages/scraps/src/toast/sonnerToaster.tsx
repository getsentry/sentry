import {Fragment, useEffect} from 'react';
import styled from '@emotion/styled';
import {Toaster} from 'sonner';

import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import {DEFAULT_TOAST_DURATION} from './types';

export {toast} from 'sonner';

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

/** Rendered after the <Toaster> so its effect runs once the toaster has subscribed. */
function ToasterReady({onReady}: {onReady: () => void}) {
  useEffect(() => {
    onReady();
  }, [onReady]);
  return null;
}

export function SonnerToaster({onReady}: {onReady: () => void}) {
  const {t} = useTranslation();

  return (
    <Fragment>
      <StyledToaster
        position="bottom-right"
        offset={{bottom: '30px', right: 'calc(30px + var(--scrollbar-size, 0px))'}}
        duration={DEFAULT_TOAST_DURATION}
        gap={12}
        visibleToasts={3}
        containerAriaLabel={t('Notifications')}
      />
      <ToasterReady onReady={onReady} />
    </Fragment>
  );
}
