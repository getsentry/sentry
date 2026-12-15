import {ResultTable, ResultTableRowHeader} from 'sentry/components/resultTable';
import type {User} from 'sentry/types/user';

import type {SelectableContainerPanel} from 'admin/components/selectableContainer';

type Props = {Panel: SelectableContainerPanel; user: User};

export function UserEmails({Panel, user}: Props) {
  const primary = user.email;
  const emails: Array<{email: string; is_verified?: boolean}> = user.emails
    ? user.emails
    : [{email: primary}];

  return (
    <Panel>
      <ResultTable>
        <thead>
          <tr>
            <th>Email</th>
            <th style={{width: 150}}>Status</th>
          </tr>
        </thead>
        <tbody>
          {emails.map((data, idx) => (
            <tr key={idx}>
              <ResultTableRowHeader>
                <strong>{data.email}</strong>
                {data.email === primary && <small> — primary </small>}
              </ResultTableRowHeader>
              <td data-label="Status">{data.is_verified ? 'Verified' : 'Unverified'}</td>
            </tr>
          ))}
        </tbody>
      </ResultTable>
    </Panel>
  );
}
