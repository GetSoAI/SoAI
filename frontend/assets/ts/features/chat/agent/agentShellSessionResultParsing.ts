/* SoAI - Chat feature agent shell session result parsing [frontend/assets/ts/features/chat/agent/agentShellSessionResultParsing.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isToolPreviewOmissionSummary } from '@core/chat/toolPreviewOmission.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { parseRequiredJsonText } from '@core/serialization/json.ts';
import { readFiniteIntegerOrNullValue, readNonNegativeIntegerOrNullValue } from '@core/types/payloadNumberReaders.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import { isArray, isObject, isString } from '@core/typeGuards.ts';
import { decodeShellOutputRange, decodeShellOutputWindow, serializeShellOutputRange, serializeShellOutputWindow, type ShellOutputRange, type ShellOutputWindow } from '@core/api/contracts/shellOutputContracts.ts';

type ParsedShellSessionToolResult = {
    sessionId: number;
    output: string;
    exitCode: number | null;
    closed: boolean;
    outputRange?: ShellOutputRange | null;
    outputWindow?: ShellOutputWindow | null;
};

const parseShellSessionId = (value: JsonValue | null | undefined): number | null => readNonNegativeIntegerOrNullValue(value);

const parseShellExitCode = (value: JsonValue | null | undefined): number | null => {
    if (value === null || value === undefined) {
        return null;
    }
    return readFiniteIntegerOrNullValue(value);
};

const parseShellOutput = (value: JsonValue | null | undefined): string | null => {
    if (!isString(value)) {
        return null;
    }
    return value;
};

const tryParseShellSessionToolResultRecord = (record: JsonObject): ParsedShellSessionToolResult | null => {
    const sessionId = parseShellSessionId(record['session_id']);
    if (sessionId === null) {
        return null;
    }
    const output = record['output'] === undefined && isToolPreviewOmissionSummary(record) ? '' : parseShellOutput(record['output']);
    if (output === null) {
        return null;
    }
    const exitCode = parseShellExitCode(record['exit_code']);
    return {
        sessionId: sessionId,
        output,
        outputRange: decodeShellOutputRange(record),
        outputWindow: decodeShellOutputWindow(record),
        exitCode: exitCode,
        closed: record['status'] === 'closed'
    };
};

const tryParseShellSessionToolResult = (value: JsonValue | null | undefined): ParsedShellSessionToolResult | null => {
    if (isString(value)) {
        const trimmed = value.trim();
        if (!trimmed) {
            return null;
        }
        if (!trimmed.startsWith('{')) {
            return null;
        }
        try {
            const parsed = parseRequiredJsonText(trimmed);
            return tryParseShellSessionToolResult(parsed);
        } catch (error) {
            errorHandler.warn('AgentShellSessionResultParsing', 'Failed to parse shell session tool result JSON', ensureError(error));
            return null;
        }
    }
    if (!isObject(value) || isArray(value)) {
        return null;
    }
    return tryParseShellSessionToolResultRecord(value);
};

const isShellSessionInProgressToolResult = (value: JsonValue | null | undefined): boolean => {
    const parsed = tryParseShellSessionToolResult(value);
    return parsed !== null && parsed.exitCode === null && !parsed.closed;
};

const serializeShellSessionToolResult = (parsed: ParsedShellSessionToolResult): Record<string, JsonValue | null> => {
    const output = parsed.outputWindow ? serializeShellOutputWindow(parsed.outputWindow) : parsed.outputRange ? serializeShellOutputRange(parsed.outputRange) : { 'session_id': parsed.sessionId, output: parsed.output };
    return {
        ...output,
        'exit_code': parsed.exitCode,
        ...(parsed.closed ? { status: 'closed' } : {})
    };
};

export { isShellSessionInProgressToolResult, serializeShellSessionToolResult, tryParseShellSessionToolResult };
export type { ParsedShellSessionToolResult };
