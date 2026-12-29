/* SoAI - Browser diagnostics for expanded tool activities [frontend/assets/ts/features/chat/message/messageview/inlineToolBrowserDiagnostics.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { isNonNegativeInteger, isPositiveInteger, isString } from '@core/typeGuards.ts';
import { isJsonArray, isJsonObject, type JsonObject } from '@core/types/jsonValues.ts';
import { renderInlineToolDisclosure } from '@features/chat/message/inlineToolDisclosure.ts';
import { renderStructuredFields } from '@features/chat/message/messageview/inlineToolFieldRendering.ts';
import type { ChatMessageRenderHost } from '@features/chat/message/messageview/types.ts';

type DiagnosticTone = 'error' | 'warning' | 'info' | 'success' | 'neutral';

interface DiagnosticLevel {
    label: string;
    group: string;
    tone: DiagnosticTone;
}

interface BrowserDiagnosticRow {
    level: DiagnosticLevel;
    message: string;
    method?: string;
    source: string;
    context: string;
    occurrences: number;
    missingSourcePosition?: boolean;
    remaining: JsonObject;
}

const formatConsoleLevel = (type: string): DiagnosticLevel => {
    const name = type.trim().toLowerCase();
    const describe = (label: string, tone: DiagnosticTone): DiagnosticLevel => ({ label, group: label, tone });
    if (name === 'error') return describe(i18n.t('logs.logLevel.options.ERROR'), 'error');
    if (name === 'warn' || name === 'warning') return describe(i18n.t('logs.logLevel.options.WARNING'), 'warning');
    if (name === 'info') return describe(i18n.t('logs.logLevel.options.INFO'), 'info');
    if (name === 'debug') return describe(i18n.t('logs.logLevel.options.DEBUG'), 'neutral');
    return describe(type, 'neutral');
};

const toConsoleRow = (record: JsonObject): BrowserDiagnosticRow | null => {
    const { type, text, url, line, column, count, ...remaining } = record;
    if (!isString(type) || type.trim() === '' || !isString(text)) return null;
    if (url !== undefined && !isString(url)) remaining['url'] = url;
    const source = toTrimmedString(url);
    const hasNoStackFrame = source === '' && line === 0 && column === 0;
    const hasLine = isNonNegativeInteger(line);
    const hasColumn = isNonNegativeInteger(column);
    const location = hasLine && !hasNoStackFrame ? [line, ...(hasColumn ? [column] : [])].map((value) => i18n.formatNumber(value, { useGrouping: false })).join(':') : '';
    if (!hasLine && line !== undefined) remaining['line'] = line;
    if ((!hasLine || !hasColumn) && column !== undefined) remaining['column'] = column;
    const hasCount = isPositiveInteger(count) && Number.isSafeInteger(count);
    if (count !== undefined && !hasCount) remaining['count'] = count;
    const occurrences = hasCount ? count : 1;
    const repetitions = occurrences > 1 ? `×${i18n.formatNumber(occurrences)}` : '';
    return { level: formatConsoleLevel(type), message: text, source, context: [location, repetitions].filter(Boolean).join(' · '), missingSourcePosition: hasNoStackFrame || !hasLine, occurrences, remaining };
};

const formatNetworkStatus = (status: number | undefined, hasFailure: boolean): DiagnosticLevel => {
    if (status === undefined) {
        const label = hasFailure ? i18n.t('chat.toolActivity.status.error') : i18n.t('common.notAvailableShort');
        return { label, group: label, tone: hasFailure ? 'error' : 'neutral' };
    }
    const label = i18n.formatNumber(status, { useGrouping: false });
    const category = Math.floor(status / 100);
    const tone = category === 5 ? 'error' : category === 4 ? 'warning' : category === 3 ? 'info' : category === 2 ? 'success' : 'neutral';
    return { label, group: `${i18n.formatNumber(category)}xx`, tone };
};

const toNetworkRow = (record: JsonObject): BrowserDiagnosticRow | null => {
    const { method, url, status, 'failure_text': failureText, 'resource_type': resourceType, ...remaining } = record;
    if (!isString(method) || method.trim() === '' || !isString(url)) return null;
    if (status !== undefined && !isNonNegativeInteger(status)) remaining['status'] = status;
    if (failureText !== undefined && !isString(failureText)) remaining['failure_text'] = failureText;
    if (resourceType !== undefined && !isString(resourceType)) remaining['resource_type'] = resourceType;
    const source = isString(failureText) ? failureText : '';
    return { level: formatNetworkStatus(isNonNegativeInteger(status) ? status : undefined, source !== ''), message: url, method, source, context: isString(resourceType) ? resourceType : '', occurrences: 1, remaining };
};

const renderDiagnosticSummary = (host: ChatMessageRenderHost, rows: readonly BrowserDiagnosticRow[], listLabel: string): string => {
    const groups = new Map<string, { label: string; tone: DiagnosticTone; count: number }>();
    let total = 0;
    for (const { level, occurrences } of rows) {
        total += occurrences;
        const key = `${level.tone}:${level.group}`;
        const group = groups.get(key);
        if (group !== undefined) group.count += occurrences;
        else groups.set(key, { label: level.group, tone: level.tone, count: occurrences });
    }
    const badges = [...groups.values()].map(({ label, tone, count }) => `<span class="ui-badge ui-badge--compact inline-tool-event-count" data-event-tone="${tone}">${host.escapeHtml(`${i18n.formatNumber(count)} ${label}`)}</span>`);
    return `<div class="inline-tool-events-summary"><strong>${host.escapeHtml(`${i18n.formatNumber(total)} ${listLabel}`)}</strong>${badges.join('')}</div>`;
};

const renderInlineBrowserDiagnostics = (host: ChatMessageRenderHost, mode: 'console' | 'network', fields: JsonObject, scrollKeyPrefix: string | null): string | null => {
    const listKey = mode === 'console' ? 'messages' : 'requests';
    const list = fields[listKey];
    if (!isJsonArray(list)) return null;
    const rows: BrowserDiagnosticRow[] = [];
    for (const record of list) {
        if (!isJsonObject(record)) return null;
        const row = mode === 'console' ? toConsoleRow(record) : toNetworkRow(record);
        if (row === null) return null;
        rows.push(row);
    }
    const label = mode === 'console' ? i18n.t('chat.export.pdf.summary.messages') : i18n.t('dashboard.sections.requests.title');
    const fieldOptions = { depth: 0, scrollKeyPrefix, path: [] };
    const rowsHtml = rows.map((row, index) => {
        const details = renderStructuredFields(host, row.remaining, { ...fieldOptions, depth: 1, path: [listKey, `[${String(index)}]`] });
        const context = row.context === '' ? '' : `<span class="inline-tool-event-context inline-tool-event-annotation" dir="auto">${host.escapeHtml(row.context)}</span>`;
        const source = row.source === '' ? '' : `<span class="inline-tool-event-source inline-tool-event-annotation" dir="auto">${host.escapeHtml(row.source)}</span>`;
        const method = row.method === undefined ? '' : `<span class="inline-tool-event-annotation">${host.escapeHtml(row.method)}</span> `;
        const message = `<div class="inline-tool-event-message"><strong dir="auto">${method}${host.escapeHtml(row.message)}</strong>${source}</div>`;
        const disclosure = details === '' ? '' : renderInlineToolDisclosure(host, `${listKey}:${String(index)}`, 'inline-tool-event-details', i18n.t('chat.toolActivity.details'), details);
        return `<li class="inline-tool-event"><span class="inline-tool-event-level" data-event-tone="${row.level.tone}">${host.escapeHtml(row.level.label)}</span>${message}${context}${disclosure}</li>`;
    });
    const { [listKey]: _events, ...remaining } = fields;
    const metadata = renderStructuredFields(host, remaining, fieldOptions);
    const footer = metadata === '' ? '' : renderInlineToolDisclosure(host, 'result-details', 'inline-tool-result-meta', i18n.t('chat.toolActivity.details'), metadata);
    const missingPositions = rows.reduce((total, row) => total + (row.missingSourcePosition === true ? row.occurrences : 0), 0);
    const positions = missingPositions ? `<p class="inline-tool-source-positions">${host.escapeHtml(`${i18n.t('chat.toolActivity.sourcePositionUnavailable')} · ${i18n.formatNumber(missingPositions)}`)}</p>` : '';
    const emptyMessage = mode === 'console' ? i18n.t('chat.toolActivity.noConsoleMessages') : i18n.t('common.none');
    const events = rows.length > 0 ? `<ul class="inline-tool-events-list" aria-label="${host.escapeAttribute(label)}">${rowsHtml.join('')}</ul>` : `<p class="inline-tool-empty-state">${host.escapeHtml(emptyMessage)}</p>`;
    return `<div class="inline-tool-diagnostics">${renderDiagnosticSummary(host, rows, label)}${events}</div>${positions}${footer}`;
};

export { renderInlineBrowserDiagnostics };
