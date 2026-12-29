/* SoAI - Shared file browser table row markup [frontend/assets/ts/core/fileexplorerbrowser/rowMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { FileBrowserGetIconSync, FileBrowserRowActions } from '@core/fileexplorerbrowser/chromeContracts.ts';
import { resolveFileEntryIconName, resolveFileEntryHeroIconName } from '@core/fileexplorerbrowser/entryIconResolution.ts';
import { resolveInputList } from '@core/dom/typedElementResolver.ts';
import { resolveFileEntryTypeLabel, resolveFileEntryTypeShortLabel } from '@core/fileexplorerbrowser/entryTypeLabels.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { FileBrowserEntry } from '@core/fileexplorerbrowser/types.ts';
import { formatBytes } from '@core/primitives/byteSize.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiAttr, uiAttributes, uiHtml, uiText } from '@core/security/uiHtml.ts';
import { renderFileHeroIcon, type FileHeroIconName } from '@core/ui/icons/heroIcons.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';

type IsRecentEntry = (entry: FileBrowserEntry) => boolean;

interface FileBrowserRowPresentation {
    readonly title: string;
    readonly tooltip: string;
    readonly description?: string;
    readonly iconName: IconName;
    readonly heroIconName: FileHeroIconName | null;
    readonly typeLabel: string;
    readonly shortTypeLabel: string;
    readonly sizeLabel: string;
    readonly modifiedLabel: string;
    readonly isDirectory: boolean;
}

const renderFileBrowserRowMarkup = (entry: FileBrowserRowPresentation, selection: TrustedHtml, getIconSync: FileBrowserGetIconSync, rowAction: string, rowAttributes: TrustedHtml): TrustedHtml => {
    const description = entry.description ? uiHtml`<span data-tooltip-overflow="text" class="file-explorer-entry-description" dir="auto">${uiText(entry.description)}</span>` : EMPTY_UI_HTML;
    const sizeCellClass = entry.isDirectory ? 'file-explorer-meta-cell file-explorer-meta-cell--directory-size' : 'file-explorer-meta-cell';
    const iconMarkup = getIconSync(entry.iconName, { size: 16, strokeWidth: 1.5 });
    const heroIconMarkup = entry.heroIconName === null ? EMPTY_UI_HTML : renderFileHeroIcon(entry.heroIconName);
    const iconClass = `file-explorer-entry-icon${entry.heroIconName === null ? '' : ' file-explorer-entry-icon--hero'}${entry.isDirectory ? '' : ' file-explorer-entry-icon--file'}`;
    const loadingIconMarkup = entry.isDirectory ? EMPTY_UI_HTML : uiHtml`<span class="file-explorer-entry-loading-icon">${getIconSync('file-generic', { size: 16, strokeWidth: 1.5 })}${entry.heroIconName === null ? EMPTY_UI_HTML : renderFileHeroIcon('file-empty')}</span>`;
    return uiHtml`<tr data-action="${uiAttr(rowAction)}"${rowAttributes} data-file-browser-entry>
        <td>${selection}</td>
        <td class="file-explorer-name-cell"><button type="button" class="file-explorer-open-btn"${renderLabelAttributes({ ariaLabel: entry.title, tooltip: entry.tooltip })}><span class="${uiAttr(iconClass)}" aria-hidden="true">${iconMarkup}${heroIconMarkup}${loadingIconMarkup}<span class="loading-spinner file-explorer-entry-open-spinner"></span></span><span dir="auto" class="file-explorer-entry-name">${uiText(entry.title)}</span></button>${description}</td>
        <td class="file-explorer-meta-cell file-explorer-meta-cell--type" aria-label="${uiAttr(entry.typeLabel)}"><span class="file-explorer-type-label file-explorer-type-label--full">${uiText(entry.typeLabel)}</span><span class="file-explorer-type-label file-explorer-type-label--short" aria-hidden="true">${uiText(entry.shortTypeLabel)}</span></td>
        <td class="${uiAttr(sizeCellClass)}"><span class="u-ltr-inline">${uiText(entry.sizeLabel)}</span></td>
        <td class="file-explorer-meta-cell"><bdi dir="ltr">${uiText(entry.modifiedLabel)}</bdi></td>
        </tr>`;
};

const renderFileBrowserEntryRowMarkup = (entry: FileBrowserEntry, actions: FileBrowserRowActions, getIconSync: FileBrowserGetIconSync, isRecentEntry: IsRecentEntry): TrustedHtml => {
    const rowAttributes = uiAttributes({ class: isRecentEntry(entry) ? 'session-recent-row' : undefined, 'data-path': entry.path, 'data-directory': entry.isDirectory ? '1' : '0' });
    const selection = actions.selectRow ? uiHtml`<input type="checkbox" class="file-explorer-row-select" data-action="${uiAttr(actions.selectRow)}" data-path="${uiAttr(entry.path)}" aria-label="${uiAttr(entry.name)}">` : EMPTY_UI_HTML;
    const iconName = resolveFileEntryIconName(entry);
    return renderFileBrowserRowMarkup(
        {
            title: entry.name,
            tooltip: entry.path,
            iconName,
            heroIconName: resolveFileEntryHeroIconName(iconName),
            typeLabel: resolveFileEntryTypeLabel(entry.typeId),
            shortTypeLabel: resolveFileEntryTypeShortLabel(entry.typeId),
            sizeLabel: entry.isDirectory ? '-' : formatBytes(entry.size, 1),
            modifiedLabel: entry.modifiedAt,
            isDirectory: entry.isDirectory
        },
        selection,
        getIconSync,
        actions.rowOpen,
        rowAttributes
    );
};

const renderFileBrowserParentRowMarkup = (parentPathValue: string, parentLabel: string, actions: FileBrowserRowActions, getIconSync: FileBrowserGetIconSync): TrustedHtml => {
    const upLabel = parentLabel;
    const iconList = renderIconSlot(getIconSync('chevron-up', { size: 16, strokeWidth: 1.5 }));
    const iconIcons = renderIconSlot(getIconSync('chevron-left', { size: 16, strokeWidth: 1.5 }));
    const nameIcon = actions.selectRow ? EMPTY_UI_HTML : uiHtml`<span class="file-explorer-entry-icon file-explorer-parent-name-icon" aria-hidden="true">${iconList}</span>`;
    return uiHtml`<tr data-action="${uiAttr(actions.rowOpen)}" data-path="${uiAttr(parentPathValue)}" data-directory="1" data-parent-row="1">
	        <td class="file-explorer-parent-icon-cell"><button type="button" class="file-explorer-open-btn"${renderLabelAttributes(upLabel)}><span class="file-explorer-parent-icon-list">${iconList}</span><span class="file-explorer-parent-icon-icons">${iconIcons}</span></button></td>
	        <td class="file-explorer-name-cell"><button type="button" class="file-explorer-open-btn file-explorer-parent-open-btn"${renderLabelAttributes(upLabel)}>${nameIcon}<span class="file-explorer-parent-label-compact" aria-hidden="true">..</span><span class="file-explorer-parent-label">${uiText(upLabel)}</span></button></td>
	        <td></td><td></td><td></td>
	    </tr>`;
};

const renderFileBrowserMessageRowMarkup = (message: string | TrustedHtml, tone: 'empty' | 'error', actions?: Pick<FileBrowserRowActions, 'clearHighlight'>): TrustedHtml => {
    const cellAttributes = uiAttributes({ class: tone === 'error' ? 'file-explorer-empty-row file-explorer-empty-row--error' : 'file-explorer-empty-row', role: tone === 'error' ? 'alert' : undefined, 'data-action': actions?.clearHighlight });
    return uiHtml`<tr><td colspan="5"${cellAttributes}>${message}</td></tr>`;
};

const renderFileBrowserLoadingRowMarkup = (label: string): TrustedHtml => uiHtml`<tr><td colspan="5" class="file-explorer-empty-row file-explorer-loading-row"><span class="loading-spinner" aria-hidden="true"></span><span>${uiText(label)}</span></td></tr>`;

const syncRowSelectionControls = (rowsBody: HTMLElement, selectedPaths: ReadonlySet<string>, selectAction: string): void => {
    const selector = `input[type="checkbox"][data-action="${selectAction}"]`;
    resolveInputList(selector, rowsBody, 'File browser row selection control').forEach((checkbox) => {
        const path = checkbox.dataset['path'];
        if (!path) {
            throw new Error('File browser row selection control requires a path');
        }
        checkbox.checked = selectedPaths.has(path);
    });
};

export { renderFileBrowserEntryRowMarkup, renderFileBrowserLoadingRowMarkup, renderFileBrowserMessageRowMarkup, renderFileBrowserParentRowMarkup, renderFileBrowserRowMarkup, syncRowSelectionControls };
