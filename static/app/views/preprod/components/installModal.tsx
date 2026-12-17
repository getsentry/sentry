import {Fragment} from 'react';
import {css} from '@emotion/react';

import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';

import {t} from 'sentry/locale';

import {InstallDetailsContent} from './installDetailsContent';

interface InstallModalProps extends Pick<ModalRenderProps, 'Header' | 'Body'> {
  artifactId: string;
  projectSlug: string;
}

function InstallModal({artifactId, Header, Body, projectSlug}: InstallModalProps) {
  return (
    <Fragment>
      <Header title={t('Download Build')} />
      <Body>
        <InstallDetailsContent artifactId={artifactId} projectSlug={projectSlug} />
      </Body>
    </Fragment>
  );
}

export function openInstallModal(artifactId: string, projectSlug: string) {
  openModal(
    deps => <InstallModal {...deps} artifactId={artifactId} projectSlug={projectSlug} />,
    {
      modalCss: css`
        max-width: 500px;
      `,
    }
  );
}
