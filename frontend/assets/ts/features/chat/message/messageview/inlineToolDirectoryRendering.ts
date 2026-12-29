/* SoAI - Expanded directory listing activity [frontend/assets/ts/features/chat/message/messageview/inlineToolDirectoryRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { partitionToolPreviewSequence } from '@core/chat/toolPreviewOmission.ts';
import { parentVirtualPath, resolveVirtualPathFromAbsolute } from '@core/fileexplorerbrowser/paths.ts';
import { i18n } from '@core/i18n/index.ts';
import { isNonEmptyString } from '@core/typeGuards.ts';
import { isJsonArray, isJsonObject, type JsonObject } from '@core/types/jsonValues.ts';
import { renderStructuredFields } from '@features/chat/message/messageview/inlineToolFieldRendering.ts';
import type { ChatMessageRenderHost } from '@features/chat/message/messageview/types.ts';

interface DirectoryEntry {
    path: string;
    isDirectory: boolean;
    children: DirectoryEntry[];
}

const renderDirectoryEntries = (host: ChatMessageRenderHost, entries: readonly DirectoryEntry[], parent: string): string => {
    const rows = entries.map((entry) => {
        const name = entry.path.slice(parent.length + 1);
        const icon = host.getIconHtml(entry.isDirectory ? 'folder' : 'file-generic', { size: 16, strokeWidth: 1.5 });
        const children = entry.children.length > 0 ? renderDirectoryEntries(host, entry.children, entry.path) : '';
        return `<li><div class="inline-tool-directory-entry">${icon}<span class="inline-tool-field-value">${host.escapeHtml(name)}</span></div>${children}</li>`;
    });
    return `<ul class="inline-tool-directory-list" role="list">${rows.join('')}</ul>`;
};

const renderInlineToolDirectory = (host: ChatMessageRenderHost, result: JsonObject): string | null => {
    const root = result['path'];
    const entries = result['entries'];
    if (!isNonEmptyString(root) || !isJsonArray(entries)) return null;

    const { items, omittedCount } = partitionToolPreviewSequence(entries);
    const entriesByPath = new Map<string, DirectoryEntry>();
    for (const entry of items) {
        if (!isJsonObject(entry) || !isNonEmptyString(entry['path'])) return null;
        const path = resolveVirtualPathFromAbsolute(root, entry['path']);
        const type = entry['type'];
        if (path === null || path === '/' || entriesByPath.has(path) || (type !== 'directory' && type !== 'file')) return null;
        entriesByPath.set(path, { path, isDirectory: type === 'directory', children: [] });
    }

    const roots: DirectoryEntry[] = [];
    for (const entry of entriesByPath.values()) {
        const parent = entriesByPath.get(parentVirtualPath(entry.path));
        if (parent?.isDirectory) parent.children.push(entry);
        else roots.push(entry);
    }

    const heading = renderStructuredFields(host, { path: root });
    const listing = roots.length > 0 ? renderDirectoryEntries(host, roots, '') : omittedCount > 0 ? '' : `<div class="inline-tool-field-value">${host.escapeHtml(i18n.t('fileExplorer.status.empty'))}</div>`;
    if (omittedCount === 0) return `${heading}${listing}`;
    const count = i18n.formatNumber(omittedCount, { signDisplay: 'always' });
    const more = omittedCount === 1 ? i18n.t('chat.inlinePreviews.folderMore.singular', { count }) : i18n.t('chat.inlinePreviews.folderMore.plural', { count });
    const omitted = `<div class="inline-tool-field-value">${host.escapeHtml(more)}</div>`;
    return `${heading}${listing}${omitted}`;
};

export { renderInlineToolDirectory };
