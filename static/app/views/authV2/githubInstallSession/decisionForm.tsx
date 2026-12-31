import {useEffect, useState} from 'react';

import {Button} from '@sentry/scraps/button';
import {Grid} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {useClickThroughDelay} from 'sentry/views/authV2/oauth/useClickThroughDelay';

type Decision = 'approve' | 'deny';

/**
 * Submits as a page load, not an API request: approving sends the browser on to
 * GitHub, and both decisions end up back on this page.
 */
export function DecisionForm({
  csrfToken,
  disabled,
  sessionId,
}: {
  csrfToken: string;
  disabled: boolean;
  sessionId: string;
}) {
  const {canInteract, remainingSeconds} = useClickThroughDelay();
  const [submitted, setSubmitted] = useState<Decision | null>(null);

  useEffect(() => {
    // Going back can restore this page as it was left, after submitting.
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted) {
        setSubmitted(null);
      }
    };
    window.addEventListener('pageshow', onPageShow);
    return () => window.removeEventListener('pageshow', onPageShow);
  }, []);

  return (
    <form
      method="POST"
      action={`/extensions/github/install-sessions/${encodeURIComponent(sessionId)}/confirm/`}
      onSubmit={event => {
        // A second submission would abort the first one and lose the cookie it sets,
        // without which this browser can't finish the request.
        if (submitted) {
          event.preventDefault();
          return;
        }
        const {submitter} = event.nativeEvent as SubmitEvent;
        setSubmitted(submitter?.getAttribute('value') === 'deny' ? 'deny' : 'approve');
      }}
    >
      <input type="hidden" name="csrfmiddlewaretoken" value={csrfToken} />
      <Grid columns="3fr 1fr" gap="md">
        <Button
          type="submit"
          name="decision"
          value="approve"
          aria-label={t('Continue to GitHub')}
          variant="primary"
          // Only the other button gets disabled. Disabling the one that was clicked would
          // drop its value from the submitted form.
          busy={submitted === 'approve'}
          disabled={disabled || !canInteract || submitted === 'deny'}
        >
          <Text tabular variant="inherit">
            {remainingSeconds
              ? t('Continue to GitHub (wait %ss)', remainingSeconds)
              : t('Continue to GitHub')}
          </Text>
        </Button>
        <Button
          type="submit"
          name="decision"
          value="deny"
          busy={submitted === 'deny'}
          disabled={disabled || submitted === 'approve'}
        >
          {t('Cancel')}
        </Button>
      </Grid>
    </form>
  );
}
