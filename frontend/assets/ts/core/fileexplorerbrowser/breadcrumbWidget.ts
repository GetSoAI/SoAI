/* SoAI - Shared file browser breadcrumb rendering [frontend/assets/ts/core/fileexplorerbrowser/breadcrumbWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import type { FileBrowserBreadcrumbActions, FileBrowserGetIconSync } from '@core/fileexplorerbrowser/chromeContracts.ts';
import { joinVirtualPath, toVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml, uiAttr, uiHtml, uiText } from '@core/security/uiHtml.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';

interface FileBrowserBreadcrumbSegment {
    label: string;
    path: string;
}

interface FileBrowserBreadcrumbOptions {
    virtualPath: string;
    displayPath: string;
    workspaceRootLabel: string;
}

interface FileBrowserBreadcrumbWidgetDependencies {
    container: HTMLElement;
    actions: FileBrowserBreadcrumbActions;
    editPathLabel: string;
    getIconSync: FileBrowserGetIconSync;
}

const buildBreadcrumbSegments = (virtualPath: string, workspaceRootLabel: string): readonly FileBrowserBreadcrumbSegment[] => {
    const segments: FileBrowserBreadcrumbSegment[] = [{ label: workspaceRootLabel, path: '/' }];
    let cumulativePath = '/';
    for (const name of toVirtualPath(virtualPath).split('/')) {
        if (!name) {
            continue;
        }
        cumulativePath = joinVirtualPath(cumulativePath, name);
        segments.push({ label: name, path: cumulativePath });
    }
    return segments;
};

const renderBreadcrumbSegment = (segment: FileBrowserBreadcrumbSegment, isLast: boolean, navigateAction: string): TrustedHtml => {
    const classValue = `ui-button-quiet file-explorer-breadcrumb__crumb${isLast ? ' file-explorer-breadcrumb__crumb--current' : ''}`;
    return uiHtml`<button type="button" class="${uiAttr(classValue)}" data-action="${uiAttr(navigateAction)}" data-path="${uiAttr(segment.path)}"${renderLabelAttributes(segment.label)}>${uiText(segment.label)}</button>`;
};

class FileBrowserBreadcrumbWidget {
    readonly #container: HTMLElement;
    readonly #actions: FileBrowserBreadcrumbActions;
    readonly #editPathLabel: string;
    readonly #getIconSync: FileBrowserGetIconSync;
    #renderedOptions: FileBrowserBreadcrumbOptions | null = null;
    #disposed = false;

    constructor(dependencies: FileBrowserBreadcrumbWidgetDependencies) {
        this.#container = dependencies.container;
        this.#actions = dependencies.actions;
        this.#editPathLabel = dependencies.editPathLabel;
        this.#getIconSync = dependencies.getIconSync;
    }

    render(options: FileBrowserBreadcrumbOptions): void {
        if (this.#disposed) {
            throw new Error('Cannot render a disposed file browser breadcrumb');
        }
        if (this.#renderedOptions?.virtualPath === options.virtualPath && this.#renderedOptions.displayPath === options.displayPath && this.#renderedOptions.workspaceRootLabel === options.workspaceRootLabel) return;
        const segments = buildBreadcrumbSegments(options.virtualPath, options.workspaceRootLabel);
        const separatorIcon = this.#getIconSync('chevron-right', { size: 14, strokeWidth: 2 });
        const crumbs = segments.map((segment, index) => {
            const separator = index === 0 ? uiHtml`` : uiHtml`<span class="file-explorer-breadcrumb__separator" aria-hidden="true">${renderIconSlot(separatorIcon)}</span>`;
            return uiHtml`<span class="file-explorer-breadcrumb__segment">${separator}${renderBreadcrumbSegment(segment, index === segments.length - 1, this.#actions.navigatePath)}</span>`;
        });
        const markup = uiHtml`<div class="file-explorer-breadcrumb__scrollport"><div class="file-explorer-breadcrumb__track">${joinUiHtml(crumbs)}<button type="button" class="file-explorer-breadcrumb__tail" data-action="${uiAttr(this.#actions.pathEditStart)}"${renderLabelAttributes(this.#editPathLabel)}></button></div></div>`;
        dom.setHTML(this.#container, markup, { escape: false });
        this.#container.dataset['currentPath'] = options.displayPath;
        this.#renderedOptions = { ...options };
    }

    dispose(): void {
        if (this.#disposed) return;
        this.#disposed = true;
    }
}

export { FileBrowserBreadcrumbWidget };
export type { FileBrowserBreadcrumbOptions, FileBrowserBreadcrumbWidgetDependencies };
