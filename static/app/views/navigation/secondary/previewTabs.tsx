import {Fragment} from 'react';
import type {RefObject} from 'react';

import {Container} from '@sentry/scraps/layout';
import {Tabs} from '@sentry/scraps/tabs';

import {t} from 'sentry/locale';

import {PreviewContent, type SecondaryNavigationTab} from './preview';

interface SecondaryNavigationPreviewTabsProps {
  focusOnOpen: (ref: RefObject<HTMLDivElement | null>) => void;
  onSelect: (id: string) => void;
  selectedId: string;
  showTabs: boolean;
  tabs: readonly SecondaryNavigationTab[];
}

export function SecondaryNavigationPreviewTabs({
  focusOnOpen,
  onSelect,
  selectedId,
  showTabs,
  tabs,
}: SecondaryNavigationPreviewTabsProps) {
  // Keep the first panel mounted when a second tab loads so its links keep focus.
  return (
    <Tabs
      aria-label={t('Navigation sections')}
      size="sm"
      value={selectedId}
      onChange={onSelect}
    >
      {({TabList, TabPanels}) => (
        <Fragment>
          <Container hidden={!showTabs} borderBottomColor="primary" padding="0 md">
            <TabList>
              {tabs.map(({id, label}) => (
                <TabList.Item key={id}>{label}</TabList.Item>
              ))}
            </TabList>
          </Container>
          <TabPanels>
            {tabs.map(({id, content}) => (
              <TabPanels.Item key={id}>
                <PreviewContent focusOnOpen={focusOnOpen}>{content}</PreviewContent>
              </TabPanels.Item>
            ))}
          </TabPanels>
        </Fragment>
      )}
    </Tabs>
  );
}
