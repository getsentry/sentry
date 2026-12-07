import {Button} from '@sentry/scraps/button';
import {Flex} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import type {CanvasPoolManager} from 'sentry/utils/profiling/canvasScheduler';
import type {DifferentialFlamegraph} from 'sentry/utils/profiling/differentialFlamegraph';

import {DifferentialFlamegraphNegationSwitch} from './differentialFlamegraphNegationSwitch';
import {DifferentialFlamegraphSettingsButton} from './differentialFlamegraphSettingsButton';
import {FlamegraphSearch} from './flamegraphSearch';

const EMPTY_SPANS: any = [];

interface DifferentialFlamegraphProps {
  canvasPoolManager: CanvasPoolManager;
  flamegraph: DifferentialFlamegraph;
  frameFilter: 'application' | 'system' | 'all';
  negated: boolean;
  onFrameFilterChange: (type: 'application' | 'system' | 'all') => void;
  onNegatedChange: (source: boolean) => void;
}
export function DifferentialFlamegraphToolbar(props: DifferentialFlamegraphProps) {
  const onResetZoom = () => {
    props.canvasPoolManager.dispatch('reset zoom', []);
  };

  return (
    <Flex
      justify="between"
      align="center"
      gap="md"
      padding="md"
      borderBottomColor="primary"
    >
      <DifferentialFlamegraphNegationSwitch
        onNegatedChange={props.onNegatedChange}
        negated={props.negated}
      />
      <FlamegraphSearch
        spans={EMPTY_SPANS}
        flamegraphs={props.flamegraph}
        canvasPoolManager={props.canvasPoolManager}
      />
      <Button size="xs" onClick={onResetZoom}>
        {t('Reset Zoom')}
      </Button>
      <DifferentialFlamegraphSettingsButton
        frameFilter={props.frameFilter}
        onFrameFilterChange={props.onFrameFilterChange}
      />
    </Flex>
  );
}
