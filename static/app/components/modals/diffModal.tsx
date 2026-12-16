import {Fragment} from 'react';
import {css} from '@emotion/react';

import type {ModalRenderProps} from '@sentry/scraps/modal/store';
import {Heading} from '@sentry/scraps/text';
import type {Theme} from '@sentry/scraps/theme';

import {IssueDiff} from 'sentry/components/issueDiff';
import {t} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import {useDetailedProject} from 'sentry/utils/project/useDetailedProject';
import {useOrganization} from 'sentry/utils/useOrganization';

interface Props extends ModalRenderProps, React.ComponentProps<typeof IssueDiff> {
  project: Project;
}

export function DiffModal({
  Body,
  Header: Header,
  Footer: _Footer,
  closeModal: _closeModal,
  modalContainerRef: _modalContainerRef,
  project,
  ...props
}: Props) {
  const organization = useOrganization();
  const {data: projectData} = useDetailedProject({
    orgSlug: organization.slug,
    projectSlug: project.slug,
  });
  // similarity-embeddings feature is only available on project details
  const similarityEmbeddingsProjectFeature = projectData?.features.includes(
    'similarity-embeddings'
  );

  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h4">{t('Issue Diff')}</Heading>
      </Header>
      <Body>
        <IssueDiff
          hasSimilarityEmbeddingsProjectFeature={similarityEmbeddingsProjectFeature}
          {...props}
        />
      </Body>
    </Fragment>
  );
}

export const modalCss = (theme: Theme) => css`
  position: absolute;
  padding: 0;
  inset: ${theme.space['2xl']};
  width: calc(100% - 2 * ${theme.space['2xl']});

  [role='document'] {
    height: 100%;
    display: flex;
    flex-direction: column;
    overflow: hidden;

    > section {
      flex: 1;
      min-height: 0;
      overflow: auto;
    }
  }
`;
