import {useLocation} from 'react-router';
import {useMutation} from '@tanstack/react-query';

import {logout} from 'sentry/actionCreators/account';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {useApi} from 'sentry/utils/useApi';

/** Signs the user out and brings them back to the current page after they sign in. */
export function useSignInAgain() {
  const api = useApi({persistInFlight: true});
  const {pathname, search} = useLocation();

  return useMutation({
    mutationFn: async () => {
      const isRedirecting = await logout(api, {redirect: false});
      if (isRedirecting) {
        return;
      }
      // The login page reads its destination from the session, not from the URL.
      await api.requestPromise('/auth/config/', {query: {next: `${pathname}${search}`}});
      testableWindowLocation.assign('/auth/login/');
    },
  });
}
