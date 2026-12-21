import {Button} from '@sentry/scraps/button';
import {withForm} from '@sentry/scraps/form';
import {Flex} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import {useDisableTransactionWidget} from 'sentry/views/dashboards/widgetBuilder/hooks/useDisableTransactionWidget';

import {widgetBuilderFormOptions} from './widgetBuilderForm';

export const SaveButtonGroup = withForm({
  ...widgetBuilderFormOptions,
  props: {} as {isEditing: boolean; onClose: () => void},
  render: function SaveButtonGroupRender({form, isEditing, onClose}) {
    const disableTransactionWidget = useDisableTransactionWidget();

    return (
      <Flex gap="lg">
        <Button onClick={onClose} variant="secondary">
          {t('Cancel')}
        </Button>
        <form.SubmitButton disabled={disableTransactionWidget}>
          {isEditing ? t('Update Widget') : t('Add Widget')}
        </form.SubmitButton>
      </Flex>
    );
  },
});
