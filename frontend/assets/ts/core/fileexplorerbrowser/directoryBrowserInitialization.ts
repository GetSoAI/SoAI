/* SoAI - Directory browser initial location resolution [frontend/assets/ts/core/fileexplorerbrowser/directoryBrowserInitialization.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { raceWithAbortSignal } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { normalizeVirtualPathSegments, parentVirtualPath, resolveVirtualPathFromAbsolute, toVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import type { DirectoryBrowserPendingTarget, FileBrowserSource } from '@core/fileexplorerbrowser/types.ts';

interface DirectoryBrowserInitialization {
    initialVirtualPath?: string | undefined;
    initialAbsolutePath?: string | undefined;
}

interface DirectoryBrowserInitializationContext {
    readonly signal: AbortSignal;
    isCurrent(): boolean;
    setRoots(rootPaths: readonly string[]): void;
    locate(location: string): Promise<DirectoryBrowserPendingTarget>;
    open(target: DirectoryBrowserPendingTarget): Promise<boolean>;
    takeOpenFailure(): Error | null;
    retainFailure(failure: Error): void;
}

const initializeHostLocation = async (context: DirectoryBrowserInitializationContext, source: Extract<FileBrowserSource, { type: 'host' }>, initialAbsolutePath: string | undefined): Promise<void> => {
    const roots = await raceWithAbortSignal(source.api.roots({ signal: context.signal }), context.signal);
    if (!context.isCurrent()) return;
    context.setRoots(roots.roots);
    const fallback: DirectoryBrowserPendingTarget = { rootPath: roots.defaultRoot, path: '/' };
    let target = fallback;
    let initialFailure: Error | null = null;
    if (initialAbsolutePath) {
        try {
            target = await context.locate(initialAbsolutePath);
        } catch (error) {
            initialFailure = ensureError(error);
        }
        if (!context.isCurrent()) return;
    }
    let opened = await context.open(target);
    if (!opened && target !== fallback && context.isCurrent()) {
        initialFailure = context.takeOpenFailure() ?? initialFailure;
        opened = await context.open(fallback);
    }
    if (opened && initialFailure) context.retainFailure(initialFailure);
};

const initializeWorkspaceLocation = async (context: DirectoryBrowserInitializationContext, source: Extract<FileBrowserSource, { type: 'workspace' }>, initialization: DirectoryBrowserInitialization): Promise<void> => {
    let requestedPath: string | null = toVirtualPath(initialization.initialVirtualPath ?? '/');
    if (initialization.initialAbsolutePath) {
        const listed = await raceWithAbortSignal(source.api.list({ path: '/', limit: 1, signal: context.signal }), context.signal);
        if (!context.isCurrent()) return;
        requestedPath = resolveVirtualPathFromAbsolute(listed.workspacePathResolved, initialization.initialAbsolutePath);
    }
    let path = (requestedPath === null ? null : normalizeVirtualPathSegments(requestedPath)) ?? '/';
    while (context.isCurrent()) {
        if ((await context.open({ rootPath: null, path })) || path === '/') return;
        path = parentVirtualPath(path);
    }
};

export { initializeHostLocation, initializeWorkspaceLocation };
export type { DirectoryBrowserInitialization, DirectoryBrowserInitializationContext };
