import {Button} from '@sentry/scraps/button';
import {withForm} from '@sentry/scraps/form';
import {Flex} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';

import {SaveButton} from './saveButton';
import {widgetBuilderFormOptions} from './widgetBuilderForm';

export const SaveButtonGroup = withForm({
  ...widgetBuilderFormOptions,
  props: {} as {isEditing: boolean; onClose: () => void},
  render: function SaveButtonGroupRender({form, isEditing, onClose}) {
    return (
      <Flex gap="lg">
        <SaveButton form={form} isEditing={isEditing} />
        <Button onClick={onClose} variant="secondary">
          {t('Cancel')}
        </Button>
      </Flex>
    );
  },
});
