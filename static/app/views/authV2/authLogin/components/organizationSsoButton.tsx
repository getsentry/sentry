import {useRef, useState} from 'react';

import {Button} from '@sentry/scraps/button';
import {useHotkeys} from '@sentry/scraps/hotkey';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {getCsrfToken} from 'sentry/utils/getCsrfToken';
import type {AuthOrganization} from 'sentry/views/authV2/authLogin/hooks/useAuthOrganization';

interface OrganizationSsoButtonProps {
  authOrganization: AuthOrganization;
  hideWhenUnavailable?: boolean;
  ssoFormAction?: string;
  /**
   * Submit the SSO form when Enter is pressed while focus is not on an
   * interactive element, such as on a page where SSO is the only option.
   */
  submitOnEnter?: boolean;
}

export function OrganizationSsoButton({
  authOrganization,
  hideWhenUnavailable = false,
  submitOnEnter = false,
  ssoFormAction,
}: OrganizationSsoButtonProps) {
  const [isSubmitting, setIsSubmitting] = useState(false);
  const formRef = useRef<HTMLFormElement>(null);
  const {provider} = authOrganization;

  useHotkeys(
    [
      {
        hotkey: 'Enter',
        callback: () => formRef.current?.requestSubmit(),
        options: {enabled: submitOnEnter && Boolean(provider) && !isSubmitting},
      },
    ],
    {preventDefault: true}
  );

  if (!provider && hideWhenUnavailable) {
    return null;
  }

  return (
    <form
      ref={formRef}
      action={ssoFormAction}
      method="POST"
      onSubmit={() => setIsSubmitting(true)}
    >
      <input type="hidden" name="csrfmiddlewaretoken" value={getCsrfToken()} />
      <input type="hidden" name="init" value="1" />
      <Tooltip
        disabled={Boolean(provider)}
        title={t('This organization does not have Single Sign-On configured')}
      >
        <Button
          busy={isSubmitting}
          disabled={!provider}
          type="submit"
          variant={provider ? 'primary' : undefined}
        >
          {t('SSO')}
        </Button>
      </Tooltip>
    </form>
  );
}
