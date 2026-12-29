/* SoAI - Chat feature inline tool activity payload rendering [frontend/assets/ts/features/chat/message/messageview/inlineToolActivityPayloadRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderAnalogClockDial } from '@core/ui/icons/analogClockDial.ts';
import { ansiToHtmlString } from '@core/ansi/htmlString.ts';
import { containsAnsi, formatTerminalControlCharacters } from '@core/ansi/sgrSegments.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderSpeechSetupFailure } from '@core/speechsetup/failure.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import { formatToolActivityPayload } from '@features/chat/message/toolActivityPayloadFormatting.ts';
import { renderInlineToolDisclosure } from '@features/chat/message/inlineToolDisclosure.ts';
import { renderInlineBrowserDiagnostics } from '@features/chat/message/messageview/inlineToolBrowserDiagnostics.ts';
import { renderInlineToolDirectory } from '@features/chat/message/messageview/inlineToolDirectoryRendering.ts';
import { renderInlineToolSearchResults } from '@features/chat/message/messageview/inlineToolSearchResults.ts';
import { renderStructuredFields } from '@features/chat/message/messageview/inlineToolFieldRendering.ts';
import { renderInlineShellTranscript } from '@features/chat/message/messageview/inlineToolShellRendering.ts';
import { omitToolResultImageFields, resolveToolResultImageRender } from '@features/chat/message/messageview/toolResultImageRendering.ts';
import { omitReadVideoResultFields, resolveReadVideoResultRender } from '@features/chat/message/messageview/toolResultReadVideoRendering.ts';
import { WEB_SEARCH_FAVICON_PLACEHOLDER_OPTIONS, isCompletedBuiltInWebSearch } from '@features/chat/message/messageview/webSearchFaviconRendering.ts';
import type { ChatMessageRenderHost } from '@features/chat/message/messageview/types.ts';
import { resolvePayloadRecord, tryExtractRecord } from '@features/chat/toolactivity/payloadReaders.ts';
import { toolResultUsesShellOutputWindow, toolUsesShellOutputWindow } from '@features/chat/toolactivity/toolLiveResultPolicy.ts';
import { resolveToolResultPresentation } from '@features/chat/toolactivity/toolOutputPresentation.ts';

const renderInlineToolSection = (host: ChatMessageRenderHost, className: string, label: string, bodyHtml: string): string => {
    const presence = className === 'inline-tool-error' ? ' data-presence data-presence-atomic' : '';
    return `<div class="${className}"${presence}><span class="inline-tool-label">${host.escapeHtml(label)}:</span>${bodyHtml}</div>`;
};

const renderInlineToolCodeBlock = (host: ChatMessageRenderHost, callId: string, suffix: 'args' | 'result', payloadText: string): string => {
    const trimmedCallId = callId.trim();
    const scrollKey = trimmedCallId ? `tool:${trimmedCallId}:${suffix}` : '';
    const scrollAttr = scrollKey ? ` data-scroll-key="${host.escapeAttribute(scrollKey)}"` : '';
    const codeHtml = containsAnsi(payloadText) ? ansiToHtmlString(payloadText) : host.escapeHtml(formatTerminalControlCharacters(payloadText));
    return `<pre class="inline-tool-field-pre"${scrollAttr} data-code-highlighted="true"><code>${codeHtml}</code></pre>`;
};

const renderPayloadStructured = (host: ChatMessageRenderHost, payload: JsonValue | undefined): string | null => {
    const record = tryExtractRecord(payload);
    return record ? renderStructuredFields(host, record) || null : null;
};

const renderToolActivityQueryRaw = (host: ChatMessageRenderHost, callId: string, payload: JsonValue | undefined, extraFields: string): string => {
    const formatted = formatToolActivityPayload(payload);
    const trimmed = formatted.trim();
    if (!trimmed && !extraFields) return '';
    const requestLabel = i18n.t('chat.toolActivity.request');
    const body = trimmed ? renderInlineToolCodeBlock(host, callId, 'args', trimmed) : '';
    return renderInlineToolSection(host, 'inline-tool-query inline-tool-query-raw', requestLabel, body + extraFields);
};

const renderToolActivityQuery = (host: ChatMessageRenderHost, callId: string, payload: JsonValue | undefined, extraFields = ''): string => {
    const record = resolvePayloadRecord(payload);
    if (!record) return renderToolActivityQueryRaw(host, callId, payload, extraFields);
    const requestLabel = i18n.t('chat.toolActivity.request');
    const trimmedCallId = callId.trim();
    const fieldsHtml = renderStructuredFields(host, record, { depth: 0, scrollKeyPrefix: trimmedCallId ? `tool:${trimmedCallId}:args:fields` : null, path: [] });
    if (!fieldsHtml && !extraFields) {
        return '';
    }
    return renderInlineToolSection(host, 'inline-tool-query inline-tool-query-structured', requestLabel, fieldsHtml + extraFields);
};

const renderDatetimeResultMetadata = (fieldsHtml: string, datetime: JsonValue | undefined): string => {
    const time = typeof datetime === 'string' ? /^\d{4}-\d{2}-\d{2}T([01]\d|2[0-3]):([0-5]\d):([0-5]\d)(?:[.Z+-]|$)/u.exec(datetime) : null;
    if (time === null) return `<div class="inline-tool-result-meta">${fieldsHtml}</div>`;
    const dial = renderAnalogClockDial({ hours: Number(time[1]), minutes: Number(time[2]), seconds: Number(time[3]) });
    return `<div class="inline-tool-result-meta inline-tool-result-meta--datetime"><div class="inline-tool-datetime-layout">${fieldsHtml}<div class="ui-analog-clock-face inline-tool-datetime-clock" aria-hidden="true">${dial.html}</div></div></div>`;
};

const renderToolActivityResult = (host: ChatMessageRenderHost, callId: string, payload: JsonValue | undefined, options: { toolLeafName?: string; completedToolName?: string | undefined; requestPayload?: JsonValue | undefined; primaryActionHtml?: string | undefined; fileViewHtml?: string; codeDiffRendered?: boolean } = {}): string => {
    const record = tryExtractRecord(payload);
    if (record) {
        const speechFailure = renderSpeechSetupFailure(record);
        if (speechFailure !== null) return `<div class="inline-tool-result">${speechFailure.html}</div>`;
        const trimmedCallId = callId.trim();
        const readVideoRender = options.toolLeafName === 'read_video' ? resolveReadVideoResultRender(host, record) : null;
        const videoFilteredRecord = readVideoRender ? omitReadVideoResultFields(record, readVideoRender) : record;
        const imageRender = readVideoRender === null && videoFilteredRecord !== null ? resolveToolResultImageRender(host, videoFilteredRecord, options.toolLeafName === undefined ? {} : { toolLeafName: options.toolLeafName }) : null;
        const imageConsumedKeys = imageRender ? imageRender.consumedKeys : [];
        const imageFilteredRecord = imageRender ? omitToolResultImageFields(videoFilteredRecord, imageConsumedKeys) : videoFilteredRecord;
        const requestRecord = options.requestPayload === undefined || options.requestPayload === null ? null : resolvePayloadRecord(options.requestPayload);
        const presentation = imageFilteredRecord
            ? resolveToolResultPresentation({
                  toolLeafName: options.toolLeafName ?? '',
                  resultRecord: imageFilteredRecord,
                  requestRecord,
                  consumedImageKeys: imageConsumedKeys
              })
            : { displayRecord: null };
        const displayRecord = presentation.displayRecord;
        const sections: string[] = [];
        const isSearch = options.completedToolName !== undefined && isCompletedBuiltInWebSearch(options.completedToolName, 'completed');
        const toolName = options.toolLeafName ?? '';
        const isBrowser = toolName.startsWith('browser_');
        if (displayRecord) {
            const scrollKeyPrefix = trimmedCallId ? `tool:${trimmedCallId}:result:fields` : null;
            const hasWindow = toolResultUsesShellOutputWindow(toolName, record);
            const shell = toolUsesShellOutputWindow(toolName) ? renderInlineShellTranscript(host, { fields: displayRecord, request: requestRecord, scrollKeyPrefix, hasWindow }) : null;
            if (shell !== null) return `<div class="inline-tool-result inline-tool-result-shell">${shell}</div>`;
            const browser = options.toolLeafName === 'browser_console' ? 'console' : options.toolLeafName === 'browser_network' ? 'network' : null;
            const diagnostics = browser === null ? null : renderInlineBrowserDiagnostics(host, browser, displayRecord, scrollKeyPrefix);
            if (diagnostics !== null) return `<div class="inline-tool-result inline-tool-result-browser">${diagnostics}</div>`;
            const searchGlyph = isSearch ? host.getIconHtml('external-link', WEB_SEARCH_FAVICON_PLACEHOLDER_OPTIONS) : null;
            const searchSource = toolName === 'tool_search' ? 'tools' : toolName === 'soai_documentation' && record['mode'] === 'search' ? 'documentation' : toolName === 'knowledge_search' ? 'knowledge' : isSearch || toolName === 'search_query' ? 'web' : null;
            if (options.completedToolName !== undefined && searchSource !== null) {
                const search = renderInlineToolSearchResults(host, displayRecord, requestRecord, scrollKeyPrefix, searchSource, searchGlyph);
                if (search !== null) return `<div class="inline-tool-result">${search}</div>`;
            }
            const leadField = toolName === 'read_file' ? 'content' : toolName === 'grep_files' ? 'matches' : toolName === 'unit_convert' ? 'expression' : toolName === 'weather' ? 'current' : toolName === 'web_fetch' || toolName === 'knowledge_web_fetch' ? 'content' : null;
            const fieldOptions = {
                depth: 0,
                scrollKeyPrefix,
                path: [],
                rawOutput: hasWindow,
                searchResults: searchGlyph === null ? undefined : { arrayPath: ['results'], glyph: searchGlyph }
            };
            const renderMetadata = (metadata: JsonObject): void => {
                const html = renderStructuredFields(host, metadata, fieldOptions);
                if (html) sections.push(renderInlineToolDisclosure(host, 'result-details', 'inline-tool-result-meta', i18n.t('chat.toolActivity.details'), html));
            };
            const renderPrimary = (className: string, html: string): void => {
                sections.push(`<div class="inline-tool-result-primary inline-tool-result-primary-${className}">${html}</div>`);
                if (options.primaryActionHtml && imageRender === null && readVideoRender === null) sections.push(options.primaryActionHtml);
            };
            const directory = toolName === 'list_dir' ? renderInlineToolDirectory(host, record) : null;
            const resultText = displayRecord['result_text'];
            const expression = displayRecord['expression'] ?? requestRecord?.['expression'];
            if (options.fileViewHtml) {
                const metadata = { ...displayRecord };
                if (toolName === 'read_file' || toolName === 'read_document') delete metadata['content'];
                if (toolName === 'grep_files') delete metadata['matches'];
                delete metadata['code_diffs'];
                renderPrimary('file-view', options.fileViewHtml);
                renderMetadata(metadata);
            } else if (options.codeDiffRendered) {
                const metadata = { ...displayRecord };
                delete metadata['code_diffs'];
                renderMetadata(metadata);
            } else if (directory !== null) {
                const metadata = { ...displayRecord };
                delete metadata['entries'];
                delete metadata['path'];
                renderPrimary('directory', directory);
                renderMetadata(metadata);
            } else if (toolName === 'calculator' && typeof expression === 'string' && typeof resultText === 'string') {
                const metadata = { ...displayRecord };
                delete metadata['expression'];
                delete metadata['result_text'];
                if (metadata['result'] === resultText) delete metadata['result'];
                renderPrimary('calculator', renderStructuredFields(host, { expression, result: resultText }, fieldOptions));
                renderMetadata(metadata);
            } else if (isBrowser && displayRecord['snapshot'] !== undefined) {
                const metadata = { ...displayRecord };
                const snapshot = displayRecord['snapshot'];
                delete metadata['snapshot'];
                renderPrimary('browser-snapshot', renderStructuredFields(host, { snapshot }, fieldOptions));
                renderMetadata(metadata);
            } else if (leadField !== null && displayRecord[leadField] !== undefined) {
                const orderedKeys = leadField === 'content' ? ['title', 'final_url', leadField] : [leadField];
                const primary: JsonObject = {};
                const metadata = { ...displayRecord };
                for (const key of orderedKeys) {
                    const value = displayRecord[key];
                    if (value === undefined) continue;
                    primary[key] = value;
                    delete metadata[key];
                }
                renderPrimary(leadField, renderStructuredFields(host, primary, fieldOptions));
                renderMetadata(metadata);
            } else {
                let fields = displayRecord;
                let browserDownloads: JsonObject | null = null;
                const downloads = displayRecord['downloads'];
                if (isBrowser && toolName !== 'browser_downloads' && downloads !== undefined) {
                    const resultFields = { ...displayRecord };
                    const downloadFolder = resultFields['downloads_dir'];
                    delete resultFields['downloads'];
                    delete resultFields['downloads_dir'];
                    if (Object.keys(resultFields).length > 0) {
                        fields = resultFields;
                        browserDownloads = downloadFolder === undefined ? { downloads } : { downloads, 'downloads_dir': downloadFolder };
                    }
                }
                const fieldsHtml = renderStructuredFields(host, fields, fieldOptions);
                if (fieldsHtml) {
                    if (toolName === 'datetime_current') sections.push(renderDatetimeResultMetadata(fieldsHtml, record['datetime_iso']));
                    else if (browserDownloads !== null) renderPrimary('browser', fieldsHtml);
                    else sections.push(imageRender || readVideoRender ? renderInlineToolDisclosure(host, 'result-details', 'inline-tool-result-meta', i18n.t('chat.toolActivity.details'), fieldsHtml) : `<div class="inline-tool-result-meta">${fieldsHtml}</div>`);
                }
                if (browserDownloads !== null) renderMetadata(browserDownloads);
            }
        }
        if (options.fileViewHtml && sections.length === 0) {
            sections.push(`<div class="inline-tool-result-primary inline-tool-result-primary-file-view">${options.fileViewHtml}</div>`);
            if (options.primaryActionHtml) sections.push(options.primaryActionHtml);
        }
        if (imageRender) {
            sections.unshift(`<div class="inline-tool-result-media">${imageRender.html}</div>`);
            if (options.primaryActionHtml) sections.splice(1, 0, options.primaryActionHtml);
        }
        if (readVideoRender) {
            sections.unshift(`<div class="inline-tool-result-media inline-tool-result-media-video">${readVideoRender.html}</div>`);
            if (options.primaryActionHtml) sections.splice(1, 0, options.primaryActionHtml);
        }
        if (options.primaryActionHtml && !sections.includes(options.primaryActionHtml)) sections.unshift(options.primaryActionHtml);
        if ((isBrowser || options.codeDiffRendered) && sections.length === 0) return '';
        if (sections.length > 0) {
            const hasRecords = isSearch || ['knowledge_search', 'mail_messages_list', 'calendar_events_list'].includes(toolName);
            return `<div class="inline-tool-result${hasRecords ? ' inline-tool-result-records' : ''}">${sections.join('')}</div>`;
        }
    }
    const formatted = formatToolActivityPayload(payload);
    const trimmed = formatted.trim();
    if (!trimmed) {
        return '';
    }
    return `<div class="inline-tool-result">${renderInlineToolCodeBlock(host, callId, 'result', trimmed)}${options.primaryActionHtml ?? ''}</div>`;
};

export { renderInlineToolSection, renderPayloadStructured, renderToolActivityQuery, renderToolActivityResult };
