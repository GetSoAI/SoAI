/* SoAI - Web search result favicon rendering [frontend/assets/ts/features/chat/message/messageview/webSearchFaviconRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { buildWebsiteFaviconUrl } from '@core/api/endpoints/webuiPreviewPaths.ts';
import { sanitizeAbsoluteHttpUrl } from '@core/security/urlSanitizer.ts';
import { uiAttr, uiHtml } from '@core/security/uiHtml.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';

const WEB_SEARCH_FAVICON_PLACEHOLDER_OPTIONS: IconOptions = { size: 14, strokeWidth: 1.5 };
const WEB_SEARCH_FAVICON_IMAGE_CLASS = 'web-search-favicon__image';
const WEB_SEARCH_FAVICON_IMAGE_SELECTOR = `img.${WEB_SEARCH_FAVICON_IMAGE_CLASS}`;
const WEB_SEARCH_FAVICON_STATE_ATTRIBUTE = 'data-favicon-load-state';

type WebSearchResultTitles = { arrayPath: readonly string[]; glyph: string };

const isCompletedBuiltInWebSearch = (toolName: string, status: string): boolean => status === 'completed' && /^web_search_[a-z0-9]+(?:_[a-z0-9]+)*$/.test(toolName);

const renderWebSearchFavicon = (record: JsonObject, glyph: string): string => {
    if (typeof record['title'] !== 'string' || !record['title'].trim() || typeof record['url'] !== 'string' || typeof record['source'] !== 'string' || typeof record['snippet'] !== 'string') return '';
    const safeUrl = sanitizeAbsoluteHttpUrl(record['url']);
    const url = safeUrl === null ? null : new URL(safeUrl);
    const src = url === null || url.username || url.password ? null : buildWebsiteFaviconUrl(url.origin);
    const image = src === null ? '' : uiHtml`<img class="${uiAttr(WEB_SEARCH_FAVICON_IMAGE_CLASS)}" src="${uiAttr(src)}" width="16" height="16" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">`.html;
    return `<span class="web-search-favicon" aria-hidden="true">${image}<span class="web-search-favicon__placeholder">${glyph}</span></span>`;
};

export { WEB_SEARCH_FAVICON_IMAGE_CLASS, WEB_SEARCH_FAVICON_IMAGE_SELECTOR, WEB_SEARCH_FAVICON_PLACEHOLDER_OPTIONS, WEB_SEARCH_FAVICON_STATE_ATTRIBUTE, isCompletedBuiltInWebSearch, renderWebSearchFavicon };
export type { WebSearchResultTitles };
