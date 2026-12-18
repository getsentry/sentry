import React, {useEffect, useState} from 'react';
import {invokeRemote} from '@forge/bridge';
import ForgeReconciler, {
  Heading,
  Link,
  SectionMessage,
  Spinner,
  Stack,
  Text,
} from '@forge/react';

// Asks Sentry for the link that connects this workspace to a Sentry organization. Sentry
// checks that the viewer administers the workspace before handing it out.
function SentrySettings() {
  const [state, setState] = useState({status: 'loading'});

  useEffect(() => {
    invokeRemote({path: '/extensions/bitbucket/forge/configure-link/', method: 'POST'})
      .then(response => {
        const body = response?.body ?? {};
        if (response?.status >= 400 || !body.link) {
          setState({status: 'error', detail: body.detail});
        } else {
          setState({status: 'ready', link: body.link});
        }
      })
      .catch(() => setState({status: 'error'}));
  }, []);

  return (
    <Stack space="space.200">
      <Heading as="h2">Connect to Sentry</Heading>
      {state.status === 'loading' && <Spinner label="Loading" />}
      {state.status === 'ready' && (
        <Stack space="space.100">
          <Text>
            Link this workspace to a Sentry organization to see commits, suspect commits
            and pull requests in Sentry.
          </Text>
          <Link href={state.link} openNewTab>
            Connect a Sentry organization
          </Link>
        </Stack>
      )}
      {state.status === 'error' && (
        <SectionMessage appearance="error">
          <Text>
            {state.detail ??
              'Sentry is still setting up this workspace. Try again in a minute.'}
          </Text>
        </SectionMessage>
      )}
    </Stack>
  );
}

ForgeReconciler.render(
  <React.StrictMode>
    <SentrySettings />
  </React.StrictMode>
);
