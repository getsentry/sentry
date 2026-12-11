import {createContext, useContext, useState} from 'react';
import styled from '@emotion/styled';

import {CompactSelect} from '@sentry/scraps/compactSelect';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {Panel} from 'sentry/components/panels/panel';
import {PanelHeader} from 'sentry/components/panels/panelHeader';

type SelectableContainerPanelProps = {
  children?: React.ReactNode;
  extraActions?: React.ReactNode;
};

export type SelectableContainerPanel = React.ComponentType<SelectableContainerPanelProps>;

type ContentRenderProps = {
  /**
   * May be used to wrap sections in panels
   */
  Panel: SelectableContainerPanel;
  /**
   * May be used to render the section selector
   */
  selector: React.ReactNode;
};

type Section = {
  /**
   * Renders the content of the section. See the ContentRenderProps to
   * understand what each injected Prop is used for.
   */
  content: (props: ContentRenderProps) => React.ReactElement;
  /**
   * Section identifier
   */
  key: string;
  /**
   * The name of the section. Rendered in the dropdown selector
   */
  name: string;
};

type Props = {
  /**
   * Each available section
   */
  sections: Section[];
  /**
   * Text rendered infront of the dropdown button
   */
  dropdownPrefix?: string;
  /**
   * When rendering the injected Panel component in content, this will be used
   * as the panel name
   */
  panelTitle?: string;
};

const SelectableContainerContext = createContext<{
  selector: React.ReactNode;
  panelTitle?: string;
}>({selector: null});

function InjectedPanel({children, extraActions}: SelectableContainerPanelProps) {
  const {panelTitle, selector} = useContext(SelectableContainerContext);

  return (
    <Panel>
      <PanelHeader hasButtons>
        <div>{panelTitle}</div>
        <Actions>
          {extraActions}
          {selector}
        </Actions>
      </PanelHeader>
      {children}
    </Panel>
  );
}

export function SelectableContainer({dropdownPrefix, sections, panelTitle}: Props) {
  const [sectionKey, setSection] = useState(sections[0]?.key ?? '');

  // Sections can change after mount, such as when an org migrates billing systems.
  const section = sections.find(s => s.key === sectionKey) ?? sections[0];

  if (section === undefined) {
    return null;
  }

  const selector = (
    <CompactSelect
      trigger={triggerProps => (
        <OverlayTrigger.Button {...triggerProps} size="xs" prefix={dropdownPrefix} />
      )}
      value={section.key}
      options={sections.map(s => ({value: s.key, label: s.name}))}
      onChange={opt => setSection(opt.value)}
    />
  );

  return (
    <SelectableContainerContext value={{panelTitle, selector}}>
      {section.content({selector, Panel: InjectedPanel})}
    </SelectableContainerContext>
  );
}

const Actions = styled('div')`
  text-transform: initial;
  font-weight: ${p => p.theme.font.weight.sans.regular};
  display: flex;
  align-items: center;
  gap: ${p => p.theme.space.md};
`;
