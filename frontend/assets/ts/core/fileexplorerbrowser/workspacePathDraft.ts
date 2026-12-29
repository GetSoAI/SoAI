/* SoAI - Shared owner-scoped workspace path draft and folder selection [frontend/assets/ts/core/fileexplorerbrowser/workspacePathDraft.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresentationOwner } from '@core/routing/router/types.ts';
import { showFolderPickerModal, type FolderPickerResult } from '@core/fileexplorerbrowser/folderPickerModal.ts';
import { resolveFolderPickerPathOverride } from '@core/fileexplorerbrowser/folderPickerPathOverride.ts';
import { resolveAbsolutePath } from '@core/fileexplorerbrowser/paths.ts';
import type { FileBrowserTaskObserver } from '@core/fileexplorerbrowser/types.ts';
import { isAbsoluteFilesystemPath } from '@core/filePathResolution.ts';
import type { WorkspaceBrowserAccess } from '@core/fileexplorerbrowser/workspaceBrowserAccess.ts';
import { toTrimmedString } from '@core/normalize.ts';

interface WorkspacePathPickerStrings {
    title: string;
    message: string;
}

const resolveWorkspaceSelection = (result: FolderPickerResult): string | null | undefined => {
    if (result.resultType !== 'selected') return undefined;
    if (result.absolutePath !== null && toTrimmedString(result.absolutePath)) return result.absolutePath;
    const override = resolveFolderPickerPathOverride(result);
    if (override !== null) return override;
    const virtualPath = toTrimmedString(result.virtualPath);
    return virtualPath || undefined;
};

const resolveWorkspaceDisplayPath = (workspacePath: string | null | undefined, currentWorkspacePath: string): string | null => {
    const fallback = toTrimmedString(currentWorkspacePath);
    const value = toTrimmedString(workspacePath);
    if (!value) return fallback || null;
    if (isAbsoluteFilesystemPath(value)) return value;
    return resolveAbsolutePath(fallback, value) ?? value;
};

class WorkspacePathDraft {
    #workspacePath: string | null = null;
    #displayPath: string | null = null;
    #currentWorkspacePath: string | null = null;

    setValue(workspacePath: string | null | undefined, currentWorkspacePath: string): void {
        this.#currentWorkspacePath = toTrimmedString(currentWorkspacePath) || null;
        this.#workspacePath = toTrimmedString(workspacePath) || null;
        this.#displayPath = resolveWorkspaceDisplayPath(workspacePath, currentWorkspacePath);
    }

    getValue(): string | null {
        return this.#workspacePath;
    }

    getSummary(): string {
        if (this.#displayPath === null) throw new Error('Workspace path is not initialized');
        return this.#displayPath;
    }

    getCurrentWorkspacePath(): string {
        if (this.#currentWorkspacePath === null) throw new Error('Current workspace path is not initialized');
        return this.#currentWorkspacePath;
    }

    async open(options: { owner: PresentationOwner; access: WorkspaceBrowserAccess; awaitTask: FileBrowserTaskObserver; readOnly: boolean; canApply: () => boolean; signal?: AbortSignal | undefined; strings: WorkspacePathPickerStrings }): Promise<boolean> {
        if (options.signal?.aborted) return false;
        const currentPath = this.#displayPath;
        const pathIsAbsolute = currentPath ? isAbsoluteFilesystemPath(currentPath) : false;
        const result = await showFolderPickerModal({
            owner: options.owner,
            source: { type: 'workspace', api: options.access.browserApi, awaitTask: options.awaitTask },
            title: options.strings.title,
            message: options.strings.message,
            ...(currentPath && pathIsAbsolute ? { initialAbsolutePathToBrowse: currentPath } : {}),
            ...(currentPath && !pathIsAbsolute ? { initialVirtualPath: currentPath } : {}),
            browseOnly: options.readOnly,
            signal: options.signal
        });
        if (options.readOnly || options.signal?.aborted || !result || !options.canApply()) return false;
        if (result.resultType === 'reset') {
            this.#workspacePath = null;
            this.#displayPath = this.getCurrentWorkspacePath();
            return true;
        }
        const selected = resolveWorkspaceSelection(result);
        if (selected === undefined) return false;
        this.#workspacePath = selected;
        this.#displayPath = resolveWorkspaceDisplayPath(selected, this.getCurrentWorkspacePath());
        return true;
    }
}

export { WorkspacePathDraft, resolveWorkspaceDisplayPath, resolveWorkspaceSelection };
export type { WorkspacePathPickerStrings };
