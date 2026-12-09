import {hasFlamegraphData} from 'sentry/components/events/interfaces/crashContent/stackTrace/flamegraph/hasFlamegraphData';
import type {Event, Frame} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';

export interface HangProfileData {
  exceptionValue: string;
  frames: Frame[];
}

/**
 * Extracts frames with flamegraph data and the associated exception info
 * from the event's exception entry.
 */
export function getHangProfileData(event: Event): HangProfileData | null {
  for (const entry of event.entries) {
    if (entry.type === EntryType.EXCEPTION) {
      for (const value of entry.data.values ?? []) {
        if (hasFlamegraphData(value.stacktrace?.frames)) {
          return {frames: value.stacktrace!.frames!, exceptionValue: value.value ?? ''};
        }
      }
    }

    if (entry.type === EntryType.STACKTRACE) {
      if (hasFlamegraphData(entry.data.frames)) {
        return {frames: entry.data.frames!, exceptionValue: ''};
      }
    }

    if (entry.type === EntryType.THREADS) {
      for (const thread of entry.data.values ?? []) {
        if (hasFlamegraphData(thread.stacktrace?.frames)) {
          return {frames: thread.stacktrace!.frames!, exceptionValue: ''};
        }
      }
    }
  }

  return null;
}
