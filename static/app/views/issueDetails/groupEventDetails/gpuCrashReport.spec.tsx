import {EventFixture} from 'sentry-fixture/event';
import {
  GpuCudaAssertEventFixture,
  GpuHangEventFixture,
  GpuPageFaultEventFixture,
} from 'sentry-fixture/gpuCrashEvent';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {BreadcrumbLevelType, BreadcrumbType} from 'sentry/types/breadcrumbs';
import {EntryType, type EntryBreadcrumbs} from 'sentry/types/event';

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
        event={GpuPageFaultEventFixture({status: 'partial', missing_dif_count: 2})}
      />
    );

    expect(
      screen.getByText(
        'The GPU faulted on a read of 0x0000021443ea0000 while running the compute shader compute_01.'
      )
    ).toBeInTheDocument();
    expect(screen.getByText('Faulting address')).toBeInTheDocument();
    expect(screen.getByText('compute_01 @ 0x000018c0')).toBeInTheDocument();
    expect(screen.getByText('CS')).toBeInTheDocument();
    expect(screen.getByText('Shipping')).toBeInTheDocument();
    expect(screen.getByText('Partial decode')).toBeInTheDocument();
    expect(
      screen.getByText(/2 shader debug info files \(\.nvdbg\) referenced by this crash/)
    ).toBeInTheDocument();
  });

  it('describes a CUDA fault by its kernel and function, without a pipeline', () => {
    render(<EventGpuCrashReport event={GpuCudaAssertEventFixture()} />);

    expect(
      screen.getByText('Warp Assert in the CUDA kernel dev_assert.')
    ).toBeInTheDocument();
    expect(screen.getAllByText('Device assert')).not.toHaveLength(0);
    expect(screen.getByText('Function')).toBeInTheDocument();
    expect(screen.getByText('Kernel')).toBeInTheDocument();
    expect(screen.queryByText('Source')).not.toBeInTheDocument();
    expect(screen.getByText('API')).toBeInTheDocument();

    // Nothing of a graphics dump: no pipeline, no shader, and not the frame the
    // assert stopped in.
    expect(screen.queryByText(/GPU pipeline/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/shader/i)).not.toBeInTheDocument();
    expect(screen.queryByText('Graphics API')).not.toBeInTheDocument();
    expect(screen.queryByText(/_wassert/)).not.toBeInTheDocument();
  });

  it('names the function apart from the CUDA kernel it ran in', () => {
    render(
      <EventGpuCrashReport
        event={GpuCudaAssertEventFixture({
          fault_category: 'page_fault',
          fault_type: 'Warp MMU Fault',
          kernel: 'integrate',
          function: 'sample_field',
          source: 'crash.cu:40',
        })}
      />
    );

    expect(
      screen.getByText(
        'Warp MMU Fault in the function sample_field of the CUDA kernel integrate.'
      )
    ).toBeInTheDocument();
    expect(screen.getByText('Source')).toBeInTheDocument();
    expect(screen.getByText('crash.cu:40')).toBeInTheDocument();
  });
});
