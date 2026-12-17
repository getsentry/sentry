import {useState} from 'react';
import {useMutation} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {ScrapsForm} from '@sentry/scraps/form';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Select} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';

import {RepoAccessHint} from 'sentry/components/repositories/repoAccessHint';
import {t, tct} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  ConnectionModalFrame,
  LockedProjectField,
  getApiErrorMessage,
} from './connectionModalFrame';
import {PathMappingList} from './pathMappingList';
import {
  saveProjectRepoConnection,
  useGroupedRepoOptions,
  useInvalidateRepoQueries,
  type RepoSelectOption,
} from './queries';
import type {PathMappingValue} from './type';
import {useConnectRepoForm} from './useConnectRepoForm';
import {hasExactDuplicate} from './warnings';

function PathsPlaceholder() {
  return (
    <Container
      borderColor="secondary"
      radius="md"
      padding="2xl"
      style={{borderStyle: 'dashed'}}
    >
      <Flex justify="center">
        <Text variant="muted">
          {t('Select a repository first to configure code paths')}
        </Text>
      </Flex>
    </Container>
  );
}

export type ConnectFormProps = ModalRenderProps & {project: Project};

export function ConnectRepositoryForm({
  Header,
  Body,
  Footer,
  closeModal,
  project,
}: ConnectFormProps) {
  const organization = useOrganization();
  const [selectedOption, setSelectedOption] = useState<RepoSelectOption | null>(null);
  const {groupedOptions, isPending: isReposPending} = useGroupedRepoOptions(
    organization.slug
  );
  const invalidateQueries = useInvalidateRepoQueries(organization.slug);

  const saveMutation = useMutation({
    mutationFn: saveProjectRepoConnection,
    onSuccess: async () => {
      await invalidateQueries(project);
      closeModal();
    },
  });

  const form = useConnectRepoForm({
    defaultValues: {
      repository: null as string | null,
      pathMappings: [] as PathMappingValue[],
    },
    onSubmit: value => {
      if (
        !selectedOption ||
        value.pathMappings.length === 0 ||
        hasExactDuplicate(value.pathMappings)
      ) {
        return;
      }
      return saveMutation
        .mutateAsync({
          orgSlug: organization.slug,
          project,
          repositoryId: selectedOption.repositoryId,
          integrationId: selectedOption.integrationId,
          pathMappings: value.pathMappings,
        })
        .then(() => {})
        .catch(() => {});
    },
  });

  const intro = (
    <Stack gap="xs">
      <Text as="p">
        {tct(
          'Link a repo to [project] so an error can take you straight to the line of code that caused it.',
          {
            project: (
              <Text as="span" bold>
                {project.slug}
              </Text>
            ),
          }
        )}
      </Text>
      <RepoAccessHint />
    </Stack>
  );

  const pathsSection = selectedOption ? (
    <Container paddingTop="2xl">
      <PathMappingList
        key={selectedOption.value}
        form={form}
        projectSlug={project.slug}
        repositoryId={selectedOption.repositoryId}
        providerKey={selectedOption.providerKey}
        defaultBranch={selectedOption.defaultBranch ?? undefined}
      />
    </Container>
  ) : (
    <Stack gap="xs" paddingTop="2xl">
      <Text size="sm" bold>
        {t('Paths')}
      </Text>
      <PathsPlaceholder />
    </Stack>
  );

  const repoField = (
    <Select
      aria-label={t('Repository')}
      options={groupedOptions}
      value={selectedOption?.value ?? null}
      onChange={option => {
        const repo = option as RepoSelectOption | null;
        setSelectedOption(repo);
        form.setFieldValue('pathMappings', [
          {stackRoot: '', sourceRoot: '', branch: repo?.defaultBranch ?? ''},
        ]);
        saveMutation.reset();
      }}
      placeholder={t('Search repositories')}
      loading={isReposPending}
      searchable
    />
  );

  return (
    <ScrapsForm form={form}>
      <form.Subscribe selector={state => state.values.pathMappings}>
        {pathMappings => {
          const canSave =
            selectedOption !== null &&
            pathMappings.length > 0 &&
            !hasExactDuplicate(pathMappings);

          const alerts = (
            <Stack gap="xs">
              {saveMutation.isError && (
                <Alert.Container>
                  <Alert variant="danger">{getApiErrorMessage(saveMutation.error)}</Alert>
                </Alert.Container>
              )}
            </Stack>
          );

          return (
            <ConnectionModalFrame
              Header={Header}
              Body={Body}
              Footer={Footer}
              closeModal={closeModal}
              title={t('Connect a repository to %(project)s', {project: project.slug})}
              intro={intro}
              alerts={alerts}
              leftLabel={t('Project')}
              leftField={<LockedProjectField project={project} />}
              rightLabel={t('Repository')}
              rightField={repoField}
              pathsSection={pathsSection}
              canSave={canSave}
              isSaving={saveMutation.isPending}
              saveButton={
                <form.SubmitButton disabled={!canSave}>{t('Save')}</form.SubmitButton>
              }
            />
          );
        }}
      </form.Subscribe>
    </ScrapsForm>
  );
}
