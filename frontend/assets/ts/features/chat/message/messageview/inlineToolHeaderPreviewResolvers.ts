/* SoAI - Chat feature inline tool header preview resolvers [frontend/assets/ts/features/chat/message/messageview/inlineToolHeaderPreviewResolvers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { formatCompactDurationFromMs } from '@core/primitives/duration.ts';
import { clampToolHeaderPreview } from '@features/chat/toolactivity/payloadTextParsing.ts';
import { resolveFirstCompactStringField, resolveFirstIntegerField, resolvePayloadRecord, tryExtractRecord, tryExtractWaitArguments, tryResolveCompactStringField } from '@features/chat/toolactivity/payloadReaders.ts';
import type { InlineToolActivitySegment } from '@features/chat/message/messageview/types.ts';

const WEATHER_LOCATION_KEYS = ['location', 'city', 'place'];
const WEATHER_FORECAST_DAYS_KEYS = ['forecast_days', 'days'];
const DATETIME_RESULT_KEYS = ['datetime_formatted', 'datetime_iso'];
const TOOL_HEADER_ARGUMENT_KEYS: ReadonlyMap<string, readonly string[]> = new Map([
    ['shell', ['cmd', 'command']],
    ['mcp_resource_read', ['uri']],
    ['browser_click', ['ref', 'selector']],
    ['memory_conversation_history', ['query', 'conv_id', 'tool_call_id', 'action']],
    ['soai_documentation', ['query']]
]);

type InlineToolHeaderPreviewResolver = (segment: InlineToolActivitySegment, toolLeafName: string) => string | null;

const resolveWeatherToolHeaderPreview = (segment: InlineToolActivitySegment, toolLeafName: string): string | null => {
    if (toolLeafName !== 'weather' || segment.inputArguments === undefined || segment.inputArguments === null) {
        return null;
    }
    const argumentsRecord = resolvePayloadRecord(segment.inputArguments);
    if (!argumentsRecord) {
        return null;
    }
    const location = resolveFirstCompactStringField(argumentsRecord, WEATHER_LOCATION_KEYS);
    const forecastDays = resolveFirstIntegerField(argumentsRecord, WEATHER_FORECAST_DAYS_KEYS);
    const parts: string[] = [];
    if (location) {
        parts.push(location);
    }
    if (forecastDays !== null) {
        parts.push(i18n.t('common.time.units.day.short', { count: String(forecastDays) }));
    }
    return parts.length > 0 ? clampToolHeaderPreview(parts.join(' - ')) : null;
};

const resolveWaitHeaderPreview = (segment: InlineToolActivitySegment, toolLeafName: string): string | null => {
    if (toolLeafName !== 'wait') {
        return null;
    }
    if (segment.inputArguments === undefined || segment.inputArguments === null) {
        return '';
    }
    const waitArguments = tryExtractWaitArguments(segment.inputArguments);
    const previewParts: string[] = [];
    if (waitArguments.seconds !== null) {
        previewParts.push(formatCompactDurationFromMs(waitArguments.seconds * 1000));
    }
    if (waitArguments.reason) {
        previewParts.push(waitArguments.reason);
    }
    return previewParts.join(', ');
};

const resolveDatetimeCurrentHeaderPreview = (segment: InlineToolActivitySegment, toolLeafName: string): string | null => {
    if (toolLeafName !== 'datetime_current') {
        return null;
    }
    const resultRecord = segment.result !== undefined && segment.result !== null ? tryExtractRecord(segment.result) : null;
    if (resultRecord) {
        const resultDatetime = resolveFirstCompactStringField(resultRecord, DATETIME_RESULT_KEYS);
        if (resultDatetime) {
            return clampToolHeaderPreview(resultDatetime);
        }
    }
    const argumentsRecord = segment.inputArguments !== undefined && segment.inputArguments !== null ? resolvePayloadRecord(segment.inputArguments) : null;
    if (argumentsRecord) {
        const argumentDatetime = tryResolveCompactStringField(argumentsRecord, 'datetime_str');
        if (argumentDatetime) {
            return clampToolHeaderPreview(argumentDatetime);
        }
    }
    return '';
};

const resolveUnitConvertHeaderPreview = (segment: InlineToolActivitySegment, toolLeafName: string): string | null => {
    if (toolLeafName !== 'unit_convert') {
        return null;
    }
    if (segment.status === 'completed') {
        const result = tryExtractRecord(segment.result);
        const expression = result ? tryResolveCompactStringField(result, 'expression') : null;
        if (expression) {
            return clampToolHeaderPreview(expression);
        }
    }
    const argumentsRecord = segment.inputArguments !== undefined && segment.inputArguments !== null ? resolvePayloadRecord(segment.inputArguments) : null;
    if (!argumentsRecord) {
        return '';
    }
    const rawValue = argumentsRecord['value'];
    const valueText = segment.status !== 'completed' && typeof rawValue === 'number' && Number.isFinite(rawValue) ? `≈${rawValue}` : null;
    const fromUnit = tryResolveCompactStringField(argumentsRecord, 'from_unit');
    const toUnit = tryResolveCompactStringField(argumentsRecord, 'to_unit');
    const sourceParts: string[] = [];
    if (valueText) {
        sourceParts.push(valueText);
    }
    if (fromUnit) {
        sourceParts.push(fromUnit);
    }
    const sourceText = sourceParts.join(' ');
    if (sourceText && toUnit) {
        return clampToolHeaderPreview(`${sourceText} → ${toUnit}`);
    }
    if (sourceText) {
        return clampToolHeaderPreview(sourceText);
    }
    if (toUnit) {
        return clampToolHeaderPreview(toUnit);
    }
    return '';
};

const resolveWriteStdinHeaderPreview = (segment: InlineToolActivitySegment, toolLeafName: string): string | null => {
    if (toolLeafName !== 'shell_write_stdin') {
        return null;
    }
    const argumentsRecord = segment.inputArguments !== undefined && segment.inputArguments !== null ? resolvePayloadRecord(segment.inputArguments) : null;
    if (argumentsRecord) {
        const stdinChars = tryResolveCompactStringField(argumentsRecord, 'chars');
        if (stdinChars) {
            return clampToolHeaderPreview(stdinChars);
        }
    }
    return '';
};

const resolveBrowserSnapshotHeaderPreview = (segment: InlineToolActivitySegment, toolLeafName: string): string | null => {
    if (toolLeafName !== 'browser_snapshot') {
        return null;
    }
    const result = tryExtractRecord(segment.result);
    const snapshot = result ? tryResolveCompactStringField(result, 'snapshot') : null;
    return snapshot ? clampToolHeaderPreview(snapshot) : '';
};

const resolveArgumentHeaderPreview: InlineToolHeaderPreviewResolver = (segment, toolLeafName) => {
    const fields = TOOL_HEADER_ARGUMENT_KEYS.get(toolLeafName);
    if (!fields) return null;

    const argumentsRecord = resolvePayloadRecord(segment.inputArguments);
    if (!argumentsRecord) return '';

    if (toolLeafName === 'soai_documentation') {
        const page = tryResolveCompactStringField(argumentsRecord, 'page');
        if (page) {
            const title = page.replace(/-/g, ' ');
            return clampToolHeaderPreview(title.charAt(0).toUpperCase() + title.slice(1));
        }
    }

    return clampToolHeaderPreview(resolveFirstCompactStringField(argumentsRecord, fields) ?? '');
};

const TOOL_HEADER_PREVIEW_RESOLVERS: readonly InlineToolHeaderPreviewResolver[] = [resolveWaitHeaderPreview, resolveWeatherToolHeaderPreview, resolveDatetimeCurrentHeaderPreview, resolveUnitConvertHeaderPreview, resolveWriteStdinHeaderPreview, resolveBrowserSnapshotHeaderPreview, resolveArgumentHeaderPreview];

const resolveToolSpecificHeaderPreview = (segment: InlineToolActivitySegment, toolLeafName: string): string | null => {
    for (const resolver of TOOL_HEADER_PREVIEW_RESOLVERS) {
        const preview = resolver(segment, toolLeafName);
        if (preview !== null) {
            return preview;
        }
    }
    return null;
};

export { resolveToolSpecificHeaderPreview };
