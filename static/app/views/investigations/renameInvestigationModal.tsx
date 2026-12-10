import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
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

const MAX_TITLE_LENGTH = 200;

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

/**
 * Why "Rename" is unavailable, if it is. A workflow overwrites the title when
 * it finishes, so a rename while it writes one would be lost.
 */
export function getRenameDisabledReason(
  investigation: Pick<InvestigationListItem, 'status'>,
  {isWritingTitle}: {isWritingTitle: boolean}
) {
  if (investigation.status === 'archived') {
    return t("Archived investigations can't be renamed");
  }
  return isWritingTitle ? t('Seer is still writing the title') : undefined;
}

export function useOpenRenameInvestigationModal() {
  const {openModal} = useModal();
  const organization = useOrganization();
  const {mutateAsync: renameInvestigation} = useRenameInvestigationMutation(
    organization.slug
  );

  return (investigation: RenameableInvestigation) =>
    openModal(
      props => (
        <RenameInvestigationModal
          {...props}
          currentTitle={investigation.title}
          onRename={title => renameInvestigation({investigation, title})}
        />
      ),
      {closeEvents: 'escape-key'}
    );
}

interface RenameInvestigationModalProps extends ModalRenderProps {
  currentTitle: string;
  onRename: (title: string) => Promise<unknown>;
}

function RenameInvestigationModal({
  Header,
  Body,
  Footer,
  closeModal,
  currentTitle,
  onRename,
}: RenameInvestigationModalProps) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {title: currentTitle},
    validators: {onDynamic: schema},
    onSubmit: async ({value, formApi}) => {
      const title = value.title.trim();
      if (title === currentTitle.trim()) {
        closeModal();
        return;
      }

      try {
        await onRename(title);
      } catch (error) {
        setFieldErrors(formApi, {
          title: {
            message:
              error instanceof RequestError && error.status === 409
                ? t(
                    'This investigation changed since you opened it. Refresh and try again.'
                  )
                : t('Unable to rename investigation.'),
          },
        });
        return;
      }
      toast.success(t('Investigation renamed.'));
      closeModal();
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
                maxLength={MAX_TITLE_LENGTH}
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
