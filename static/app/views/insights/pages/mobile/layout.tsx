import {Fragment} from 'react';
import {Outlet, useMatches} from 'react-router';

import {DocumentationHint} from 'sentry/components/documentationHint';
import {
  MODULE_DESCRIPTION,
  MODULE_DOC_LINK,
  MODULE_TITLE,
} from 'sentry/views/insights/mobile/screens/settings';
import {ModuleName} from 'sentry/views/insights/types';

import {MobileHeader} from './mobilePageHeader';

function MobileVitalsHeader() {
  return (
    <MobileHeader
      headerTitle={{
        type: 'page-title',
        label: MODULE_TITLE,
        labelTooltip: (
          <DocumentationHint docsUrl={MODULE_DOC_LINK}>
            {MODULE_DESCRIPTION}
          </DocumentationHint>
        ),
      }}
      module={ModuleName.MOBILE_VITALS}
    />
  );
}

export default function MobileLayout() {
  const handle = useMatches().at(-1)?.handle as {module?: ModuleName} | undefined;

  return (
    <Fragment>
      {handle && 'module' in handle ? (
        handle.module === ModuleName.MOBILE_VITALS ? (
          <MobileVitalsHeader />
        ) : (
          <MobileHeader module={handle.module} />
        )
      ) : null}
      <Outlet />
    </Fragment>
  );
}
