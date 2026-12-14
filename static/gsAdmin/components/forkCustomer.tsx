import {useMutation} from '@tanstack/react-query';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Heading} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import type {Organization} from 'sentry/types/organization';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {
  getLocalityUrlOptions,
  getLocalityDataFromOrganization,
  getLocalities,
} from 'sentry/utils/cells';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useNavigate} from 'sentry/utils/useNavigate';

import {
  adminAuditDefaults,
  adminAuditSchema,
} from 'admin/components/adminConfirmationModal';

const schema = adminAuditSchema.extend({
  regionUrl: z.string().min(1, 'Region is required'),
});

const defaultValues: z.input<typeof schema> = {regionUrl: '', ...adminAuditDefaults};

/**
 * Modal for duplicating an organization into another region
 */
export function ForkCustomerAction({
  Header,
  Body,
  Footer,
  closeModal,
  organization,
}: ModalRenderProps & {organization: Organization}) {
  const navigate = useNavigate();

  const mutation = useMutation({
    mutationFn: (regionUrl: string) =>
      fetchMutation<{uuid: string}>({
        method: 'POST',
        url: getApiUrl('/organizations/$organizationIdOrSlug/fork/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        options: {host: regionUrl},
      }),
    onSuccess: (response, regionUrl) => {
      const locality = getLocalities().find(r => r.url === regionUrl);
      closeModal();
      navigate(`/_admin/relocations/${locality?.name}/${response.uuid}/`);
      toast.success('The relocation job has started!');
    },
    onError: error => {
      const detail = error instanceof RequestError && error.responseJSON?.detail;
      toast.error(
        typeof detail === 'string' ? detail : 'Unable to update the customer account'
      );
    },
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    // The fork endpoint does not accept the audit fields, so they are not sent.
    onSubmit: ({value}) => mutation.mutateAsync(value.regionUrl).catch(() => {}),
  });

  const currentRegionData = getLocalityDataFromOrganization(organization);
  const localityOptions = getLocalityUrlOptions(
    currentRegionData ? [currentRegionData] : []
  );

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Heading as="h4">Fork Customer</Heading>
      </Header>
      <Body>
        <Stack gap="xl">
          <form.AppField name="regionUrl">
            {field => (
              <field.Layout.Stack
                label="Duplicate into Region"
                hintText="Choose which region to duplicate this organization's low volume metadata into. This will kick off a SAAS->SAAS relocation job, but the source organization will not be affected."
                required
              >
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={localityOptions}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <Stack gap="lg">
            <form.AppField name="ticketURL">
              {field => (
                <field.Layout.Stack label="TicketURL">
                  <field.Input
                    type="url"
                    value={field.state.value}
                    onChange={field.handleChange}
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
            <form.AppField name="notes">
              {field => (
                <field.Layout.Stack label="Notes">
                  <field.TextArea
                    autosize
                    value={field.state.value}
                    onChange={field.handleChange}
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
          </Stack>
        </Stack>
      </Body>
      <Footer>
        <Flex align="center" gap="xl">
          <Button onClick={closeModal}>Cancel</Button>
          <form.SubmitButton variant="danger">
            Fork Customer into Another Region
          </form.SubmitButton>
        </Flex>
      </Footer>
    </form.AppForm>
  );
}
