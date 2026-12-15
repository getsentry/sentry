import {withFieldGroup} from '@sentry/scraps/form';

import {DetectorNameBreadcrumbs} from 'sentry/views/detectors/components/forms/common/breadcrumbs';

export const DetectorFormBreadcrumbs = withFieldGroup({
  defaultValues: {name: ''},
  render: ({group}) => (
    <group.Field name="name">
      {field => (
        <DetectorNameBreadcrumbs
          value={field.state.value}
          // Name errors come from the server via setFieldErrors, which the field's type can't see.
          error={(field.state.meta.errors[0] as {message: string} | undefined)?.message}
          onChange={field.handleChange}
        />
      )}
    </group.Field>
  ),
});
