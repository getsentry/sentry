import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Heading, Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {AccountBadge} from 'sentry/views/authV2/components/accountBadge';
import {useAuthPageLoading} from 'sentry/views/authV2/useAuthPageLoading';

import {
  SocialSignupForm,
  type SocialSignupDetails,
} from 'getsentry/components/signupForm/socialSignupForm';

const socialSignupQueryOptions = apiOptions.as<SocialSignupDetails>()('/signup/social/', {
  staleTime: 0,
});

/**
 * Finishes a signup that started with a social login whose identity has no
 * Sentry account.
 */
export default function SocialSignup() {
  const navigate = useNavigate();
  const {data: details, isPending, isError} = useQuery(socialSignupQueryOptions);
  useAuthPageLoading(isPending);

  if (isPending) {
    return null;
  }

  return (
    <Stack width="100%" maxWidth="400px" gap="2xl">
      <Heading as="h1" size="3xl" align="center">
        {t('Create your Account')}
      </Heading>
      {isError ? (
        <Alert variant="warning">
          {tct('This sign up has expired. [login:Sign in] again to continue.', {
            login: <Link to="/auth/login/" />,
          })}
        </Alert>
      ) : (
        <Stack gap="2xl">
          <Stack gap="sm">
            <Text as="p" size="sm" variant="muted">
              {tct('Signing up with your [provider] account…', {
                provider: details.providerName,
              })}
            </Text>
            <AccountBadge
              user={{
                id: '',
                ip_address: '',
                name: details.name || details.email,
                email: details.email,
                username: details.email,
              }}
              onSwitchAccount={() => navigate('/auth/login/')}
            />
          </Stack>
          <SocialSignupForm
            details={details}
            onComplete={nextUrl => testableWindowLocation.assign(nextUrl)}
          />
        </Stack>
      )}
    </Stack>
  );
}
