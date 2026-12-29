/* SoAI - Shell output range and window contracts [frontend/assets/ts/core/api/contracts/shellOutputContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { readRequiredNonNegativeIntegerValue, readRequiredPositiveIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { isBoolean, isString } from '@core/typeGuards.ts';
import { isUnicodeScalarText, textLineCount, unicodeCodePointLength } from '@core/primitives/text.ts';

interface ShellOutputRange {
    sessionId: number | null;
    output: string;
    startChars: number;
    endChars: number;
}

interface ShellOutputWindow extends ShellOutputRange {
    sourceId: string;
    retainedStartChars: number;
    retainedEndChars: number;
    hasOlder: boolean;
    hasNewer: boolean;
    reset: boolean;
    revision: number;
    maxChars: number;
    maxLines: number;
}

interface ShellOutputWindowRequest {
    sourceId?: string;
    afterChars?: number;
    beforeChars?: number;
}

const decodeShellOutputRange = (value: JsonValue | undefined): ShellOutputRange | null => {
    if (!isJsonObject(value) || (value['output_is_truncated'] === true && value['output_window'] === undefined)) return null;
    if (value['output_offset_chars'] === undefined && value['next_output_offset_chars'] === undefined) return null;
    const output = value['output'];
    const startChars = readRequiredNonNegativeIntegerValue(value['output_offset_chars'], 'output_offset_chars');
    const endChars = readRequiredNonNegativeIntegerValue(value['next_output_offset_chars'], 'next_output_offset_chars');
    const sessionId = value['session_id'] === undefined && value['output_window'] !== undefined ? null : readRequiredNonNegativeIntegerValue(value['session_id'], 'session_id');
    if (!isString(output) || !isUnicodeScalarText(output) || endChars - startChars !== unicodeCodePointLength(output)) throw new TypeError('Shell output range does not match its text.');
    return { sessionId, output, startChars, endChars };
};

const decodeShellOutputWindow = (value: JsonValue | undefined): ShellOutputWindow | null => {
    if (!isJsonObject(value) || value['output_window'] === undefined) return null;
    const range = decodeShellOutputRange(value);
    if (range === null) throw new TypeError('Shell output window requires a complete visible range.');
    const window = requireRecord(value['output_window'], 'output_window');
    const sourceId = window['source_id'];
    const hasOlder = window['has_older'];
    const hasNewer = window['has_newer'];
    const reset = window['reset'];
    if (!isString(sourceId) || !sourceId || !isBoolean(hasOlder) || !isBoolean(hasNewer) || !isBoolean(reset)) throw new TypeError('Shell output window identity or state is invalid.');
    const retainedStartChars = readRequiredNonNegativeIntegerValue(window['retained_start_chars'], 'retained_start_chars');
    const retainedEndChars = readRequiredNonNegativeIntegerValue(window['retained_end_chars'], 'retained_end_chars');
    const startChars = readRequiredNonNegativeIntegerValue(window['start_chars'], 'start_chars');
    const endChars = readRequiredNonNegativeIntegerValue(window['end_chars'], 'end_chars');
    const revision = readRequiredNonNegativeIntegerValue(window['revision'], 'revision');
    const maxChars = readRequiredPositiveIntegerValue(window['max_chars'], 'max_chars');
    const maxLines = readRequiredPositiveIntegerValue(window['max_lines'], 'max_lines');
    const lines = textLineCount(range.output);
    if (startChars !== range.startChars || endChars !== range.endChars || retainedStartChars > startChars || retainedEndChars < endChars || endChars - startChars > maxChars || lines > maxLines || hasOlder !== startChars > retainedStartChars || hasNewer !== endChars < retainedEndChars) throw new TypeError('Shell output window bounds are inconsistent.');
    return { ...range, sourceId, retainedStartChars, retainedEndChars, hasOlder, hasNewer, reset, revision, maxChars, maxLines };
};

const serializeShellOutputRange = (range: ShellOutputRange): JsonObject => ({ ...(range.sessionId === null ? {} : { 'session_id': range.sessionId }), output: range.output, 'output_offset_chars': range.startChars, 'next_output_offset_chars': range.endChars });

const serializeShellOutputWindow = (window: ShellOutputWindow): JsonObject => ({
    ...serializeShellOutputRange(window),
    'output_is_truncated': window.startChars > 0 || window.endChars < window.retainedEndChars,
    'output_total_chars': window.retainedEndChars,
    'output_truncated_chars': window.retainedEndChars - (window.endChars - window.startChars),
    'output_window': { 'source_id': window.sourceId, 'start_chars': window.startChars, 'end_chars': window.endChars, 'retained_start_chars': window.retainedStartChars, 'retained_end_chars': window.retainedEndChars, 'has_older': window.hasOlder, 'has_newer': window.hasNewer, reset: window.reset, revision: window.revision, 'max_chars': window.maxChars, 'max_lines': window.maxLines }
});

export { decodeShellOutputRange, decodeShellOutputWindow, serializeShellOutputRange, serializeShellOutputWindow };
export type { ShellOutputRange, ShellOutputWindow, ShellOutputWindowRequest };
