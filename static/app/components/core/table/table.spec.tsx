import type {ComponentProps} from 'react';
import {expectTypeOf} from 'expect-type';
import type {LocationDescriptor} from 'history';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {TableCore} from '@sentry/scraps/table';

it('accepts existing app sort destinations', () => {
  expectTypeOf<LocationDescriptor>().toExtend<
    NonNullable<ComponentProps<typeof TableCore.HeadCell>['to']>
  >();
});

it('navigates through the app router when a sort link is clicked', async () => {
  const {router} = render(
    <TableCore columns={[{key: 'duration'}]}>
      <TableCore.Head>
        <TableCore.Row>
          <TableCore.HeadCell to="/sorted/">Duration</TableCore.HeadCell>
        </TableCore.Row>
      </TableCore.Head>
    </TableCore>,
    {initialRouterConfig: {location: {pathname: '/before/'}}}
  );

  await userEvent.click(screen.getByRole('link', {name: 'Duration'}));

  expect(router.location.pathname).toBe('/sorted/');
});
