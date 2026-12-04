import {Outlet} from 'react-router';

import {NoProjectMessage} from 'sentry/components/noProjectMessage';
import {useOrganization} from 'sentry/utils/useOrganization';

function PerformanceContainer() {
  const organization = useOrganization();

  return (
    <NoProjectMessage organization={organization}>
      <Outlet />
    </NoProjectMessage>
  );
}

export default PerformanceContainer;
