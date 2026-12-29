/* SoAI - File explorer page control layer initial content controller [frontend/assets/ts/pages/fileexplorer/controllers/page/FileExplorerInitialContentController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { raceWithAbortSignal, throwIfAborted } from '@core/errors/abort.ts';

interface FileExplorerInitialContentDependencies {
    initialPath: string;
    highlightPath: string | null;
    initialSearch: string;
    isDisposed: () => boolean;
    runTask: (task: () => Promise<void>) => Promise<void>;
    initialize: (path: string, signal: AbortSignal | null) => Promise<void>;
    revealPath: (path: string) => Promise<boolean>;
    applyInitialSearch: (query: string, signal: AbortSignal) => Promise<boolean>;
    openPreview: () => Promise<void>;
}

class FileExplorerInitialContentController {
    readonly #dependencies: FileExplorerInitialContentDependencies;
    #initialReady: Promise<void> | null = null;

    constructor(dependencies: FileExplorerInitialContentDependencies) {
        this.#dependencies = dependencies;
    }

    async reveal(signal: AbortSignal): Promise<void> {
        const dependencies = this.#dependencies;
        throwIfAborted(signal);
        if (dependencies.isDisposed()) return;
        if (dependencies.initialSearch) {
            if (!(await dependencies.applyInitialSearch(dependencies.initialSearch, signal))) return;
        } else if (dependencies.highlightPath !== null) {
            if (!(await dependencies.revealPath(dependencies.highlightPath))) return;
        }
        throwIfAborted(signal);
        if (!dependencies.isDisposed()) await dependencies.openPreview();
    }

    prepare(signal: AbortSignal | null): Promise<void> {
        if (this.#initialReady) {
            return this.#initialReady;
        }
        const initialLoad = this.#dependencies.runTask(async () => {
            if (this.#dependencies.isDisposed()) {
                return;
            }
            throwIfAborted(signal);
            const initialization = this.#dependencies.initialize(this.#dependencies.initialPath, signal);
            await (signal ? raceWithAbortSignal(initialization, signal) : initialization);
        });
        const trackedInitialLoad = initialLoad.finally(() => {
            if (this.#initialReady === trackedInitialLoad) {
                this.#initialReady = null;
            }
        });
        this.#initialReady = trackedInitialLoad;
        return trackedInitialLoad;
    }
}

export { FileExplorerInitialContentController };
export type { FileExplorerInitialContentDependencies };
