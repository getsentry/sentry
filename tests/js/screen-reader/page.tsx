import {useState} from 'react';
import {createRoot} from 'react-dom/client';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import {ScrapsProvider} from '@sentry/scraps/provider';
import {Heading, Text} from '@sentry/scraps/text';
import '@sentry/scraps/reset.css';

const schema = z.object({name: z.string().min(2, 'Name must be at least 2 characters')});

function ProjectSettings() {
  const [deleted, setDeleted] = useState(false);
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {name: '', alerts: false},
    validators: {onDynamic: schema.extend({alerts: z.boolean()})},
  });

  return (
    <Stack as="main" gap="xl" padding="xl">
      <Heading as="h1">Project settings</Heading>
      <form.AppForm form={form}>
        <form.AppField name="name">
          {field => (
            <field.Layout.Row label="Name" hintText="Shown in the sidebar" required>
              <field.Input value={field.state.value} onChange={field.handleChange} />
            </field.Layout.Row>
          )}
        </form.AppField>
        <form.AppField name="alerts">
          {field => (
            <field.Layout.Row label="Send alerts">
              <field.Switch checked={field.state.value} onChange={field.handleChange} />
            </field.Layout.Row>
          )}
        </form.AppField>
        <form.SubmitButton>Save changes</form.SubmitButton>
      </form.AppForm>
      <Button
        variant="danger"
        onClick={() =>
          openConfirmModal({
            title: 'Delete project?',
            message: 'This removes all of its issues.',
            confirmText: 'Delete',
            onConfirm: () => setDeleted(true),
          })
        }
      >
        Delete project
      </Button>
      <Text role="status">{deleted ? 'Project deleted' : null}</Text>
    </Stack>
  );
}

const root = document.createElement('div');
document.body.append(root);
createRoot(root).render(
  <ScrapsProvider colorScheme="light">
    <ProjectSettings />
  </ScrapsProvider>
);
