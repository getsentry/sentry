import {Fragment, type ComponentProps} from 'react';

import {NotFound} from 'sentry/components/errors/notFound';

import {TopBar} from './navigation/topBar';
import {BreadcrumbTitle} from './settings/components/settingsBreadcrumb/breadcrumbTitle';

interface NotFoundPageProps {
  /**
   * Names what is missing in the top bar.
   */
  title: string;
  /**
   * Label of the parent breadcrumb, which links to `returnTo`. Settings pages can leave
   * it out because their parents come from the route.
   */
  parent?: string;
  returnTo?: ComponentProps<typeof NotFound>['returnTo'];
}

/**
 * A 404 that keeps the top bar of the page it replaces.
 */
export function NotFoundPage({title, parent, returnTo}: NotFoundPageProps) {
  return (
    <Fragment>
      {/* Route parents can link to the missing page itself, so `parent` replaces them. */}
      {parent && returnTo ? (
        <TopBar.Slot
          name="breadcrumbs"
          title={{type: 'page-title', label: title}}
          items={[{type: 'link', label: parent, to: returnTo.to}]}
        />
      ) : (
        <BreadcrumbTitle title={title} />
      )}
      <NotFound returnTo={returnTo} />
    </Fragment>
  );
}
