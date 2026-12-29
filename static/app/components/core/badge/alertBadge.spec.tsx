import {render, screen} from 'sentry-test/reactTestingLibrary';

import {IncidentStatus} from 'sentry/types/alerts';

import {AlertBadge} from './alertBadge';

describe('AlertBadge', () => {
  it.each([
    {status: undefined, label: 'Resolved'},
    {status: IncidentStatus.CLOSED, label: 'Resolved'},
    {status: IncidentStatus.OPENED, label: 'Resolved'},
    {status: IncidentStatus.WARNING, label: 'Warning'},
    {status: IncidentStatus.CRITICAL, label: 'Critical'},
  ])('labels status $status as $label', ({status, label}) => {
    render(<AlertBadge status={status} />);
    expect(screen.getByLabelText(label)).toBeInTheDocument();
    expect(screen.queryByText(label)).not.toBeInTheDocument();
  });
});
