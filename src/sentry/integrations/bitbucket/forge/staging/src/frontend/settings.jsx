import React, {useState} from 'react';
import {invokeRemote} from '@forge/bridge';
import ForgeReconciler, {
  Button,
  Form,
  FormFooter,
  FormSection,
  Heading,
  Label,
  Link,
  SectionMessage,
  Stack,
  Text,
  Textfield,
  useForm,
} from '@forge/react';

// Asks Sentry for the link that connects this workspace to the Sentry organization the
// viewer names. Sentry checks that the viewer administers the workspace before handing
// it out, and the link only works for that organization.
function SentrySettings() {
  const [state, setState] = useState({status: 'idle'});
  const {handleSubmit, register} = useForm();

  const getLink = ({organizationSlug}) => {
    setState({status: 'loading'});
    invokeRemote({
      path: '/extensions/bitbucket/forge/configure-link/',
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: {organizationSlug: (organizationSlug ?? '').trim()},
    })
      .then(response => {
        const body = response?.body ?? {};
        if (response?.status >= 400 || !body.link) {
          setState({status: 'error', detail: body.detail});
        } else {
          setState({status: 'ready', link: body.link, organization: body.organization});
        }
      })
      .catch(() => setState({status: 'error'}));
  };

  return (
    <Stack space="space.200">
      <Heading as="h2">Connect to Sentry</Heading>
      <Text>
        Link this workspace to a Sentry organization to see commits, suspect commits and
        pull requests in Sentry.
      </Text>
      <Form onSubmit={handleSubmit(getLink)}>
        <FormSection>
          <Label labelFor="organizationSlug">Sentry organization slug</Label>
          <Textfield id="organizationSlug" {...register('organizationSlug')} />
        </FormSection>
        <FormFooter align="start">
          <Button
            type="submit"
            appearance="primary"
            isDisabled={state.status === 'loading'}
          >
            Get link
          </Button>
        </FormFooter>
      </Form>
      {state.status === 'ready' && (
        <Link href={state.link} openNewTab>
          {`Link this workspace to ${state.organization?.name ?? 'Sentry'}`}
        </Link>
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
