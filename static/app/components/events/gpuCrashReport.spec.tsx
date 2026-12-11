import {EventFixture} from 'sentry-fixture/event';
import {
  CudaCrashEventFixture,
  GpuHangEventFixture,
  GpuPageFaultEventFixture,
} from 'sentry-fixture/gpuCrashEvent';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {BreadcrumbLevelType, BreadcrumbType} from 'sentry/types/breadcrumbs';
import {EntryType, type EntryBreadcrumbs} from 'sentry/types/event';

import {getGPUCrashContextData} from './contexts/knownContext/gpuCrash';
import {EventGpuCrashReport} from './gpuCrashReport';

describe('EventGpuCrashReport', () => {
  it('renders nothing unless the exception mechanism is a GPU crash', () => {
    render(
      <EventGpuCrashReport
        event={EventFixture({contexts: GpuHangEventFixture().contexts})}
      />
    );

    expect(screen.queryByText('GPU Crash Report')).not.toBeInTheDocument();
  });

  it('explains a shader hang with its pipeline stage, recovery and GPU markers', async () => {
    render(<EventGpuCrashReport event={GpuHangEventFixture()} />);

    expect(
      screen.getByText(
        'The GPU stopped responding while running the vertex shader vertex_01, so the operating system reset it.'
      )
    ).toBeInTheDocument();
    expect(screen.getByText('Timeout / TDR')).toBeInTheDocument();
    expect(screen.getAllByText('Draw Triangle')).toHaveLength(2);
    expect(
      screen.getByText('D3D12HelloNsightAftermath.exe @ 0x7ff63915997a')
    ).toBeInTheDocument();
    expect(screen.getByText('Engine State: Rendering.')).toBeInTheDocument();
    expect(screen.queryByText('Faulting address')).not.toBeInTheDocument();

    await userEvent.hover(screen.getByText('VS'));
    expect(await screen.findByText('Faulted in this stage')).toBeInTheDocument();
    expect(
      screen.getByText('shader 59339c1ea8934740 · PC 0x00000330 · 1 warps')
    ).toBeInTheDocument();
  });

  it('describes the executing marker when the operation name repeats', () => {
    const event = GpuHangEventFixture();
    event.entries
      .find((entry): entry is EntryBreadcrumbs => entry.type === EntryType.BREADCRUMBS)
      ?.data.values.unshift({
        type: BreadcrumbType.INFO,
        level: BreadcrumbLevelType.INFO,
        category: 'gpu.marker',
        message: 'Draw Triangle',
        data: {Pipe: 'Top', Status: 'Finished', Type: 'User'},
      });

    render(<EventGpuCrashReport event={event} />);

    expect(
      screen.getByText('Executing · Bottom of pipe · User marker')
    ).toBeInTheDocument();
  });

  it('uses singular copy for one missing shader debug file', () => {
    render(<EventGpuCrashReport event={GpuHangEventFixture({missing_dif_count: 1})} />);

    expect(
      screen.getByText(
        /1 shader debug info file \(\.nvdbg\) referenced by this crash was/
      )
    ).toBeInTheDocument();
  });

  it('shows the page fault, faulted warp, compute lane and Unreal build', () => {
    render(
      <EventGpuCrashReport
        event={GpuPageFaultEventFixture({
          status: 'partial',
          missing_dif_count: 2,
          engine: 0,
        })}
      />
    );

    expect(
      screen.getByText(
        'The GPU faulted on a read of 0x0000021443ea0000 while running the compute shader compute_01.'
      )
    ).toBeInTheDocument();
    expect(screen.getByText('Faulting address')).toBeInTheDocument();
    expect(screen.getByText('0')).toBeInTheDocument();
    expect(screen.getByText('compute_01 @ 0x000018c0')).toBeInTheDocument();
    expect(screen.getByText('CS')).toBeInTheDocument();
    expect(screen.getByText('Shipping')).toBeInTheDocument();
    expect(screen.getByText('Partial decode')).toBeInTheDocument();
    expect(
      screen.getByText(/2 shader debug info files \(\.nvdbg\) referenced by this crash/)
    ).toBeInTheDocument();
  });

  it('shows a CUDA kernel fault instead of the graphics pipeline', () => {
    render(<EventGpuCrashReport event={CudaCrashEventFixture()} />);

    expect(
      screen.getByText(
        'The CUDA kernel oob_global_write(int*, int) hit a Warp MMU Fault at crash.cu:23.'
      )
    ).toBeInTheDocument();
    expect(screen.getAllByText('Xid 31 (inferred from the exception)')).toHaveLength(2);
    expect(screen.getAllByText('block (0,0,0) thread (128,0,0)')).toHaveLength(2);
    expect(screen.getAllByText('device 0 · SM 0 · warp 4 · lane 0')).toHaveLength(2);
    expect(screen.getAllByText('0x100052a77a0')).toHaveLength(2);
    expect(screen.queryByText(/GPU pipeline/)).not.toBeInTheDocument();
    expect(screen.queryByText(/shader/i)).not.toBeInTheDocument();
  });

  it('shortens a long CUDA kernel name and shows it in full on hover', async () => {
    const lambda = 'at::native::index_kernel_impl<at::native::OpaqueType<4> >(long)';
    const kernel = `void at::native::index_elementwise_kernel<128, ${lambda}::{lambda(int)#1}>(long, ${lambda})`;
    const short =
      'void at::native::index_elementwise_kernel<128, at::native::index_k…Type<4> >(long)::{lambda(int)#1}>';
    render(<EventGpuCrashReport event={CudaCrashEventFixture({kernel})} />);

    const names = screen.getAllByText(short);
    expect(names).toHaveLength(2);
    expect(screen.queryByText(kernel)).not.toBeInTheDocument();

    await userEvent.hover(names[0]!);
    expect(await screen.findByText(kernel)).toBeInTheDocument();
  });

  it('drops only the arguments when the rest of a CUDA kernel name fits', () => {
    const kernel = `fill<int>(${'unsigned long, '.repeat(10)}int (*)(int))`;
    render(<EventGpuCrashReport event={CudaCrashEventFixture({kernel})} />);

    expect(screen.getAllByText('fill<int>')).toHaveLength(2);
  });

  it('cuts a long CUDA symbol to one line, shown on hover and copied in full', async () => {
    const scrollWidth = jest
      .spyOn(Element.prototype, 'scrollWidth', 'get')
      .mockReturnValue(200);
    const writeText = jest.fn().mockResolvedValue(undefined);
    Object.assign(navigator, {clipboard: {writeText}});
    const symbol = `_ZN2at6native${'24index_elementwise_kernel'.repeat(8)}`;
    render(
      <EventGpuCrashReport event={CudaCrashEventFixture({kernel_mangled: symbol})} />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Copy symbol'}));
    expect(writeText).toHaveBeenCalledWith(symbol);

    await userEvent.hover(screen.getByText(symbol));
    await waitFor(() => expect(screen.getAllByText(symbol)).toHaveLength(2));
    scrollWidth.mockRestore();
  });

  it('labels the PC of a CUDA assert, which has no error PC', () => {
    render(
      <EventGpuCrashReport
        event={CudaCrashEventFixture({
          fault_category: 'gpu_assert',
          error_pc: undefined,
          pc: '0x100052a7870',
          pc_source: 'lane_pc',
        })}
      />
    );

    expect(screen.getAllByText('0x100052a7870 (lane PC, no error PC)')).toHaveLength(2);
    expect(screen.getAllByText('Error PC')).toHaveLength(2);
  });

  it('says a stopped CUDA warp is not a reported fault', () => {
    render(
      <EventGpuCrashReport
        event={CudaCrashEventFixture({
          fault_category: 'unknown',
          fault_type: 'Warp Stopped',
          fault_code: undefined,
          kernel: 'trap_kernel()',
          source: 'crash.cu:35',
          error_pc: undefined,
          faulting_warps: 0,
          pc: '0x100052a7710',
          pc_source: 'stopped_warp',
        })}
      />
    );

    expect(
      screen.getByText(/The dump reports no fault. A warp stopped in the CUDA kernel/)
    ).toHaveTextContent('trap_kernel() at crash.cu:35.');
    expect(screen.getByText('Where a warp stopped')).toBeInTheDocument();
    expect(screen.queryByText('Where it faulted')).not.toBeInTheDocument();
    expect(screen.getAllByText('No fault reported')).toHaveLength(2);
    expect(screen.getAllByText('0x100052a7710 (where a warp stopped)')).toHaveLength(2);
    expect(
      screen.queryByText(/^(Unknown GPU fault|Fault|Faulting warps|Exception|Error PC)$/)
    ).not.toBeInTheDocument();

    const data = {
      error_pc_valid: false,
      fault_category: 'unknown' as const,
      fault_type: 'Warp Stopped',
      faulting_warps: 0,
    };
    const subjects = (pc_source: 'stopped_warp' | 'error_pc') =>
      getGPUCrashContextData({data: {...data, pc_source}}).map(row => row.subject);
    expect(subjects('stopped_warp').sort()).toEqual(['Type', 'pc_source']);
    expect(subjects('error_pc')).toHaveLength(5);
  });

  it('explains a CUDA dump with no fault location', () => {
    render(
      <EventGpuCrashReport
        event={CudaCrashEventFixture({
          fault_category: 'unknown',
          kernel: undefined,
          error_pc: undefined,
          pc: undefined,
        })}
      />
    );

    expect(
      screen.getByText('A CUDA program crashed, but the dump does not say where.')
    ).toBeInTheDocument();
  });
});
