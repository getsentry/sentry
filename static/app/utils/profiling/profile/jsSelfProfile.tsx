import {CallTreeNode} from 'sentry/utils/profiling/callTreeNode';
import {stackMarkerToHumanReadable} from 'sentry/utils/profiling/formatters/stackMarkerToHumanReadable';
import {Frame} from 'sentry/utils/profiling/frame';
import {resolveJSSelfProfilingStack} from 'sentry/utils/profiling/jsSelfProfiling';

import {Profile} from './profile';
import type {createFrameIndex} from './utils';

function sortJSSelfProfileSamples(samples: Readonly<JSSelfProfiling.Trace['samples']>) {
  return samples.toSorted((a, b) => {
    return a.stackId - b.stackId;
  });
}
export class JSSelfProfile extends Profile {
  static FromProfile(
    profile: JSSelfProfiling.Trace,
    frameIndex: ReturnType<typeof createFrameIndex>,
    options: {type: 'flamechart' | 'flamegraph'}
  ): JSSelfProfile {
    // In the case of JSSelfProfiling, we need to index the abstract marker frames
    // as they will otherwise not be present in the ProfilerStack.
    const markers: JSSelfProfiling.Marker[] = [
      'gc',
      'layout',
      'other',
      'paint',
      'script',
      'style',
    ];

    for (const marker of markers) {
      frameIndex[marker] = new Frame(
        {
          key: marker,
          name: stackMarkerToHumanReadable(marker),
          line: undefined,
          column: undefined,
          is_application: false,
        },
        'web'
      );
    }

    const firstSample = profile.samples[0];
    const lastSample = profile.samples.at(-1);
    if (!firstSample || !lastSample) {
      throw new Error('Expected at least one sample in a JS self profile');
    }
    const startedAt = firstSample.timestamp;
    const endedAt = lastSample.timestamp;

    const jsSelfProfile = new JSSelfProfile({
      duration: endedAt - startedAt,
      startedAt,
      endedAt,
      name: 'JSSelfProfiling',
      unit: 'milliseconds',
      threadId: 0,
      type: options.type,
    });

    const samples =
      options.type === 'flamegraph'
        ? sortJSSelfProfileSamples(profile.samples)
        : profile.samples;

    if (options.type === 'flamechart') {
      // Keep the initial zero-weight stack because the next sample can share its frames.
      jsSelfProfile.appendSample(
        resolveJSSelfProfilingStack(
          profile,
          firstSample.stackId,
          frameIndex,
          firstSample.marker
        ),
        0
      );
    }

    // Weights use adjacent samples in display order, which can differ from timestamp order.
    let previous: JSSelfProfiling.Sample | undefined;
    for (const sample of samples) {
      if (previous) {
        // A GC sample can have an empty stack. Show it on top of the previous stack.
        // https://github.com/WICG/js-self-profiling/issues/59
        const stackId =
          sample.marker === 'gc' && options.type === 'flamechart'
            ? previous.stackId
            : sample.stackId;
        jsSelfProfile.appendSample(
          resolveJSSelfProfilingStack(profile, stackId, frameIndex, sample.marker),
          sample.timestamp - previous.timestamp
        );
      }
      previous = sample;
    }

    return jsSelfProfile.build();
  }

  appendSample(stack: Frame[], weight: number): void {
    this.trackSampleStats(weight);

    let node = this.callTree;
    const framesInStack: CallTreeNode[] = [];

    for (const frame of stack) {
      const last = node.children[node.children.length - 1];

      if (last && !last.isLocked() && last.frame === frame) {
        node = last;
      } else {
        const parent = node;
        node = new CallTreeNode(frame, node);
        parent.children.push(node);
      }

      node.totalWeight += weight;

      // TODO: This is On^2, because we iterate over all frames in the stack to check if our
      // frame is a recursive frame. We could do this in O(1) by keeping a map of frames in the stack
      // We check the stack in a top-down order to find the first recursive frame.
      for (let j = framesInStack.length - 1; j >= 0; j--) {
        const ancestor = framesInStack[j];
        if (ancestor?.frame === node.frame) {
          // The recursion edge is bidirectional
          ancestor.recursive = node;
          node.recursive = ancestor;
          break;
        }
      }

      framesInStack.push(node);
    }

    node.selfWeight += weight;

    if (weight > 0) {
      this.minFrameDuration = Math.min(weight, this.minFrameDuration);
    }

    // Lock the stack node, so we make sure we dont mutate it in the future.
    // The samples should be ordered by timestamp when processed so we should never
    // iterate over them again in the future.
    for (const child of node.children) {
      child.lock();
    }

    for (const stackNode of framesInStack) {
      stackNode.count++;
    }

    // If node is the same as the previous sample, add the weight to the previous sample
    const lastIndex = this.samples.length - 1;
    const lastWeight = this.weights[lastIndex];
    if (node === this.samples[lastIndex] && lastWeight !== undefined) {
      this.weights[lastIndex] = lastWeight + weight;
    } else {
      this.samples.push(node);
      this.weights.push(weight);
    }
  }

  build(): this {
    this.duration = Math.max(
      this.duration,
      this.weights.reduce((a, b) => a + b, 0)
    );

    // We had no frames with duration > 0, so set min duration to timeline duration
    // which effectively disables any zooming on the flamegraphs
    if (
      this.minFrameDuration === Number.POSITIVE_INFINITY ||
      this.minFrameDuration === 0
    ) {
      this.minFrameDuration = this.duration;
    }

    return this;
  }
}
