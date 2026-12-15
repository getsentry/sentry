import {initializeOrg} from 'sentry-test/initializeOrg';
import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import type {ModalRenderProps} from '@sentry/scraps/modal';
import {ModalTitle} from '@sentry/scraps/modal';

import {TraceItemDataset} from 'sentry/types/traceItem';

import {SaveQueryModal} from './saveQueryModal';

const stubEl = (props: {children?: React.ReactNode}) => <div>{props.children}</div>;

describe('SaveQueryModal', () => {
  let initialData!: ReturnType<typeof initializeOrg>;

  beforeEach(() => {
    initialData = initializeOrg();
  });

  it('should render', () => {
    const saveQuery = jest.fn();
    render(
      <SaveQueryModal
        Header={stubEl}
        Title={ModalTitle}
        Footer={stubEl as ModalRenderProps['Footer']}
        Body={stubEl as ModalRenderProps['Body']}
        CloseButton={stubEl}
        closeModal={() => {}}
        organization={initialData.organization}
        saveQuery={saveQuery}
        traceItemDataset={TraceItemDataset.SPANS}
      />
    );

    expect(screen.getByText('Create a New Query')).toBeInTheDocument();
    expect(screen.getByText('Cancel')).toBeInTheDocument();
    expect(screen.getByText('Name')).toBeInTheDocument();
    expect(screen.getByText('Starred')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', {name: 'Starred'})).toBeInTheDocument();
  });

  it('should call saveQuery', async () => {
    const saveQuery = jest.fn();
    render(
      <SaveQueryModal
        Header={stubEl}
        Title={ModalTitle}
        Footer={stubEl as ModalRenderProps['Footer']}
        Body={stubEl as ModalRenderProps['Body']}
        CloseButton={stubEl}
        closeModal={() => {}}
        organization={initialData.organization}
        saveQuery={saveQuery}
        traceItemDataset={TraceItemDataset.SPANS}
      />
    );

    await userEvent.type(
      screen.getByTitle('Enter a name for your new query'),
      'Query Name'
    );

    await userEvent.click(screen.getByLabelText('Create a New Query'));

    await waitFor(() =>
      expect(saveQuery).toHaveBeenCalledWith(
        expect.objectContaining({name: 'Query Name'})
      )
    );
  });

  it('should render rename ui', () => {
    const saveQuery = jest.fn();
    render(
      <SaveQueryModal
        Header={stubEl}
        Title={ModalTitle}
        Footer={stubEl as ModalRenderProps['Footer']}
        Body={stubEl as ModalRenderProps['Body']}
        CloseButton={stubEl}
        closeModal={() => {}}
        organization={initialData.organization}
        saveQuery={saveQuery}
        name="Initial Query Name"
        traceItemDataset={TraceItemDataset.SPANS}
      />
    );

    expect(screen.getByRole('textbox')).toHaveValue('Initial Query Name');
    expect(screen.getByText('Rename Query')).toBeInTheDocument();
    expect(screen.getByText('Save Changes')).toBeInTheDocument();
  });

  it('should render ui with logs dataset', () => {
    const saveQuery = jest.fn();
    render(
      <SaveQueryModal
        Header={stubEl}
        Title={ModalTitle}
        Footer={stubEl as ModalRenderProps['Footer']}
        Body={stubEl as ModalRenderProps['Body']}
        CloseButton={stubEl}
        closeModal={() => {}}
        organization={initialData.organization}
        saveQuery={saveQuery}
        name="Initial Query Name"
        traceItemDataset={TraceItemDataset.LOGS}
      />
    );

    expect(screen.getByRole('textbox')).toHaveValue('Initial Query Name');
    expect(screen.getByText('Rename Query')).toBeInTheDocument();
    expect(screen.getByText('Save Changes')).toBeInTheDocument();
  });
});
