import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex} from '@sentry/scraps/layout';
import {useModal} from '@sentry/scraps/modal';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Heading} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';

import {useRenameInvestigationMutation} from './api';
import type {InvestigationListItem} from './types';

type RenameableInvestigation = Pick<InvestigationListItem, 'id' | 'title' | 'version'>;

// Matches the title's `max_length` in `src/sentry/notebooks/endpoints/validators/notebook.py`.
const MAX_TITLE_LENGTH = 255;

const schema = z.object({
  title: z
    .string()
    .trim()
    .min(1, t('Please set a title for this investigation'))
    .max(
      MAX_TITLE_LENGTH,
      t('Investigation titles cannot be longer than %s characters', MAX_TITLE_LENGTH)
    ),
});

export function useOpenRenameInvestigationModal() {
  const {openModal} = useModal();
  const organization = useOrganization();
  const {mutateAsync: renameInvestigation} = useRenameInvestigationMutation(
    organization.slug
  );

  /**
   * `displayedTitle` prefills the field when it differs from the saved title,
   * like a title Seer is still writing. Saving it unchanged still renames.
   */
  return (investigation: RenameableInvestigation, displayedTitle?: string) =>
    openModal(
      props => (
        <RenameInvestigationModal
          {...props}
          displayedTitle={displayedTitle ?? investigation.title}
          savedTitle={investigation.title}
          onRename={title => renameInvestigation({investigation, title})}
        />
      ),
      {closeEvents: 'escape-key'}
    );
}

interface RenameInvestigationModalProps extends ModalRenderProps {
  displayedTitle: string;
  onRename: (title: string) => Promise<unknown>;
  savedTitle: string;
}

function RenameInvestigationModal({
  Header,
  Body,
  Footer,
  closeModal,
  displayedTitle,
  onRename,
  savedTitle,
}: RenameInvestigationModalProps) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {title: displayedTitle},
    validators: {onDynamic: schema},
    onSubmit: async ({value}) => {
      const {title} = schema.parse(value);
      if (title === savedTitle) {
        closeModal();
        return;
      }

      await onRename(title).then(
        () => {
          toast.success(t('Investigation renamed.'));
          closeModal();
        },
        error => {
          toast.error(
            error instanceof RequestError && error.status === 409
              ? t(
                  'Seer or a teammate changed this investigation while you were renaming it. Close this and try again.'
                )
              : t('Unable to rename investigation.')
          );
        }
      );
    },
  });

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Heading as="h3" size="xl">
          {t('Rename investigation')}
        </Heading>
      </Header>

      <Body>
        <form.AppField name="title">
          {field => (
            <field.Layout.Stack label={t('Title')} required>
              <field.Input
                value={field.state.value}
                onChange={field.handleChange}
                autoFocus
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
      </Body>

      <Footer>
        <Flex gap="sm" justify="end">
          <Button onClick={closeModal}>{t('Cancel')}</Button>
          <form.SubmitButton>{t('Save')}</form.SubmitButton>
        </Flex>
      </Footer>
    </form.AppForm>
  );
}
