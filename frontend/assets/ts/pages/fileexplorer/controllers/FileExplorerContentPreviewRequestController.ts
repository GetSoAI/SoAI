/* SoAI - File explorer page control layer content preview request controller [frontend/assets/ts/pages/fileexplorer/controllers/FileExplorerContentPreviewRequestController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { LifecycleRun } from '@core/lifecycle/lifecycleScope.ts';

class FileExplorerContentPreviewRequestController {
    #run: LifecycleRun | null = null;
    #path: string | null = null;

    requirePath(path: string, message: string): string {
        if (!path.trim()) {
            throw new Error(message);
        }
        return path;
    }

    signal(): AbortSignal {
        if (!this.#run) throw new Error('No preview session');
        return this.#run.signal;
    }

    begin(path: string, run: LifecycleRun): void {
        this.#path = path;
        this.#run?.controller.abort();
        this.#run = run;
    }

    isCurrent(run: LifecycleRun): boolean {
        return this.#run === run && !run.signal.aborted;
    }

    currentPath(): string | null {
        return this.#path;
    }

    setCurrentPath(path: string | null): void {
        this.#path = path;
    }

    clear(): void {
        this.#path = null;
        this.#run?.controller.abort();
        this.#run = null;
    }
}

export { FileExplorerContentPreviewRequestController };
