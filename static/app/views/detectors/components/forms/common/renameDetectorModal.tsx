import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {useModal} from '@sentry/scraps/modal';
import type {ModalRenderProps} from '@sentry/scraps/modal';

import {t} from 'sentry/locale';

// Matches `max_length` on the detector validator, which 400s past it.
const MAX_NAME_LENGTH = 200;

const schema = z.object({
  name: z
    .string()
    .trim()
    .min(1, t('Please set a name for this monitor'))
    .max(
      MAX_NAME_LENGTH,
      t('Monitor names cannot be longer than %s characters', MAX_NAME_LENGTH)
    ),
});

/**
 * Opens a modal that renames the monitor in the form. The name is saved with
 * the rest of the form when it is submitted.
 */
export function useOpenRenameDetectorModal(onRename: (name: string) => void) {
  const {openModal} = useModal();

  return (name: string) =>
    openModal(
      props => <RenameDetectorModal {...props} name={name} onRename={onRename} />,
      {closeEvents: 'escape-key'}
    );
}

interface RenameDetectorModalProps extends ModalRenderProps {
  name: string;
  onRename: (name: string) => void;
}

function RenameDetectorModal({
  Header,
  Body,
  Footer,
  closeModal,
  name,
  onRename,
}: RenameDetectorModalProps) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {name},
    validators: {onDynamic: schema},
    onSubmit: ({value}) => {
      onRename(schema.parse(value).name);
      closeModal();
    },
  });

  return (
    <form.AppForm form={form}>
      <Header title={t('Rename Monitor')} />

      <Body>
        <form.AppField name="name">
          {field => (
            <field.Layout.Stack label={t('Name')} required>
              <field.Input
                value={field.state.value}
                onChange={field.handleChange}
                maxLength={MAX_NAME_LENGTH}
                autoFocus
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
      </Body>

      <Footer>
        <Button onClick={closeModal}>{t('Cancel')}</Button>
        <form.SubmitButton>{t('Save')}</form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}
