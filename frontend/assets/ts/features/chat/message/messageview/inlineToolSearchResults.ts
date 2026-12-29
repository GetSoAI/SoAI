/* SoAI - Expanded search tool results [frontend/assets/ts/features/chat/message/messageview/inlineToolSearchResults.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { sanitizeAbsoluteHttpUrl } from '@core/security/urlSanitizer.ts';
import { isString } from '@core/typeGuards.ts';
import { isJsonArray, isJsonObject, type JsonObject } from '@core/types/jsonValues.ts';
import { renderInlineToolDisclosure } from '@features/chat/message/inlineToolDisclosure.ts';
import { renderStructuredFields } from '@features/chat/message/messageview/inlineToolFieldRendering.ts';
import { renderWebSearchFavicon } from '@features/chat/message/messageview/webSearchFaviconRendering.ts';
import type { ChatMessageRenderHost } from '@features/chat/message/messageview/types.ts';

const renderSearchTitle = (host: ChatMessageRenderHost, title: string, url: string, favicon: string): string => {
    const safeUrl = sanitizeAbsoluteHttpUrl(url);
    const target = safeUrl === null ? null : new URL(safeUrl);
    const text = host.escapeHtml(title);
    const destination = target !== null && !target.username && !target.password ? host.escapeAttribute(target.href) : '';
    const link = destination ? `<a class="external-link-confirmation" href="${destination}" data-href="${destination}">${text}</a>` : text;
    return `<div class="inline-tool-search-title" dir="auto">${favicon}<strong>${link}</strong></div>`;
};

const renderInlineToolSearchResults = (host: ChatMessageRenderHost, fields: JsonObject, request: JsonObject | null, scrollKeyPrefix: string | null, searchSource: 'web' | 'knowledge' | 'documentation' | 'tools', glyph: string | null): string | null => {
    const { results: searchResults, 'loaded_tools': loadedTools, count, ...remaining } = fields;
    const results = searchSource === 'tools' ? loadedTools : searchResults;
    if (searchSource !== 'tools' && loadedTools !== undefined) remaining['loaded_tools'] = loadedTools;
    const knowledge = searchSource === 'knowledge';
    const documentation = searchSource === 'documentation';
    if (!isJsonArray(results)) return null;
    const options = { depth: 0, scrollKeyPrefix, path: [] };
    const rows: string[] = [];
    const resultMetadata: string[] = [];
    for (const [index, item] of results.entries()) {
        const result = searchSource === 'tools' && isString(item) ? { title: item, snippet: '' } : item;
        if (!isJsonObject(result)) return null;
        const titleKey = documentation ? 'page_title' : knowledge && isString(result['filename']) ? 'filename' : knowledge && !isString(result['title']) ? 'document_id' : 'title';
        const snippetKey = (documentation || knowledge) && isString(result['content']) ? 'content' : 'snippet';
        const urlKey = knowledge ? 'source_url' : 'url';
        const { [titleKey]: title, [snippetKey]: snippet, [urlKey]: url, source, ...metadata } = result;
        const section = documentation && isString(metadata['section']) ? metadata['section'] : '';
        if (section) delete metadata['section'];
        if (!isString(title) || !title.trim() || !isString(snippet)) return null;
        if (!isString(url) && url !== undefined) metadata[urlKey] = url;
        if (!isString(source) && source !== undefined) metadata['source'] = source;
        const urlText = isString(url) ? url : '';
        const favicon = glyph === null ? '' : renderWebSearchFavicon(result, glyph);
        const identity = renderSearchTitle(host, title, urlText, favicon);
        const citation = urlText ? `<span dir="auto">${host.escapeHtml(urlText)}</span>` : '';
        const sourceText = section || (isString(source) ? source : '');
        const provider = sourceText ? `<span dir="auto">${host.escapeHtml(sourceText)}</span>` : '';
        const sourceLine = citation || provider ? `<div class="inline-tool-search-source">${citation}${provider}</div>` : '';
        const details = renderStructuredFields(host, metadata, { ...options, depth: 1, path: ['results', `[${String(index)}]`] });
        if (details) resultMetadata.push(`<div class="inline-tool-search-details"><strong>${host.escapeHtml(title)}</strong>${details}</div>`);
        rows.push(`<li class="inline-tool-search-hit">${identity}${sourceLine}${snippet ? `<p class="inline-tool-search-snippet" dir="auto">${host.escapeHtml(snippet)}</p>` : ''}</li>`);
    }
    if (documentation) delete remaining['mode'];
    if (count !== undefined && count !== results.length) remaining['count'] = count;
    if (remaining['query'] === request?.['query']) delete remaining['query'];
    const extras = renderStructuredFields(host, remaining, options);
    const metadata = extras + resultMetadata.join('');
    const footer = metadata ? renderInlineToolDisclosure(host, 'result-details', 'inline-tool-result-meta', i18n.t('chat.toolActivity.details'), metadata) : '';
    const label = i18n.t('pages.search.resultsTitle');
    const number = i18n.formatNumber(results.length);
    const resultsHtml = rows.length > 0 ? `<ul class="inline-tool-search-list" aria-label="${host.escapeAttribute(label)}">${rows.join('')}</ul>` : `<p class="inline-tool-empty-state">${host.escapeHtml(i18n.t('common.none'))}</p>`;
    return `<div class="inline-tool-search-results"><div class="inline-tool-search-summary"><strong>${host.escapeHtml(label)}</strong><span>${host.escapeHtml(number)}</span></div>${resultsHtml}</div>${footer}`;
};

export { renderInlineToolSearchResults };
