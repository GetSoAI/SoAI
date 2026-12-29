/* SoAI - Shared file browser navigation history [frontend/assets/ts/core/fileexplorerbrowser/navigationHistory.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setAriaBusy } from '@core/ui/controls/ariaBusy.ts';

interface FileBrowserNavigationHistoryHost<TLocation> {
    navigate: (location: TLocation) => Promise<TLocation | null | void>;
    resetSearchOnNavigation?: () => void;
    navigateSameLocation?: (() => Promise<void>) | undefined;
}

interface FileBrowserNavigationHistoryButtons {
    home: HTMLButtonElement;
    previous: HTMLButtonElement;
    next: HTMLButtonElement;
    up: HTMLButtonElement;
}

interface FileBrowserNavigationHistoryOptions<TLocation> {
    host: FileBrowserNavigationHistoryHost<TLocation>;
    buttons: FileBrowserNavigationHistoryButtons;
    initialLocation: TLocation | null;
    home: TLocation | null;
    equals: (first: TLocation, second: TLocation) => boolean;
    parentOf: (location: TLocation) => TLocation | null;
}

interface FileBrowserNavigationTransition<TLocation> {
    type: 'direct' | 'history';
    target: TLocation;
    targetIndex: number | null;
}

class FileBrowserNavigationHistory<TLocation> {
    readonly #host: FileBrowserNavigationHistoryHost<TLocation>;
    readonly #buttons: FileBrowserNavigationHistoryButtons;
    readonly #equals: (first: TLocation, second: TLocation) => boolean;
    readonly #parentOf: (location: TLocation) => TLocation | null;
    #home: TLocation | null;
    #locations: TLocation[] = [];
    #currentIndex = -1;
    #current: TLocation | null;
    #isLoading = true;
    #transition: FileBrowserNavigationTransition<TLocation> | null = null;
    #disposed = false;

    constructor(options: FileBrowserNavigationHistoryOptions<TLocation>) {
        this.#host = options.host;
        this.#buttons = options.buttons;
        this.#equals = options.equals;
        this.#parentOf = options.parentOf;
        this.#home = options.home;
        this.#current = options.initialLocation;
        this.#syncButtons();
    }

    handleBrowserState(location: TLocation, isLoading: boolean): void {
        if (this.#disposed) {
            return;
        }
        this.#current = location;
        this.#isLoading = isLoading;
        if (!isLoading) {
            this.#commitTerminalLocation(location);
        }
        this.#syncButtons();
    }

    setBusy(isBusy: boolean): void {
        if (this.#disposed || this.#isLoading === isBusy) {
            return;
        }
        this.#isLoading = isBusy;
        this.#syncButtons();
    }

    commitLocation(location: TLocation): void {
        if (this.#disposed) {
            return;
        }
        this.#current = location;
        this.#home ??= location;
        this.#commitTerminalLocation(location);
        this.#syncButtons();
    }

    resetLocation(location: TLocation): void {
        if (this.#disposed) return;
        this.#home = location;
        this.#locations = [];
        this.commitLocation(location);
    }

    async navigate(location: TLocation): Promise<void> {
        if (this.#disposed) {
            return;
        }
        if (!this.#isLoading && this.#current !== null && this.#equals(location, this.#current)) {
            await this.#host.navigateSameLocation?.();
            return;
        }
        await this.#runTransition({ type: 'direct', target: location, targetIndex: null });
    }

    async navigateHome(): Promise<void> {
        if (!this.#isBusy() && this.#home !== null) {
            await this.navigate(this.#home);
        }
    }

    async navigateUp(): Promise<void> {
        if (this.#disposed || this.#isBusy() || this.#current === null) {
            return;
        }
        const parent = this.#parentOf(this.#current);
        if (parent !== null) {
            await this.navigate(parent);
        }
    }

    async navigatePrevious(): Promise<void> {
        if (this.#disposed || this.#isBusy() || this.#currentIndex <= 0) {
            return;
        }
        await this.#runHistoryTransition(this.#currentIndex - 1);
    }

    async navigateNext(): Promise<void> {
        if (this.#disposed || this.#isBusy() || this.#currentIndex >= this.#locations.length - 1) {
            return;
        }
        await this.#runHistoryTransition(this.#currentIndex + 1);
    }

    destroy(): void {
        this.#disposed = true;
        this.#transition = null;
        this.#locations = [];
        this.#currentIndex = -1;
        this.#syncButtons();
    }

    async #runHistoryTransition(targetIndex: number): Promise<void> {
        const target = this.#locations[targetIndex];
        if (target === undefined) {
            throw new Error('File browser history entry is unavailable');
        }
        await this.#runTransition({ type: 'history', target, targetIndex });
    }

    async #runTransition(transition: FileBrowserNavigationTransition<TLocation>): Promise<void> {
        this.#transition = transition;
        this.#host.resetSearchOnNavigation?.();
        this.#syncButtons();
        let outcome: TLocation | null | void = undefined;
        try {
            outcome = await this.#host.navigate(transition.target);
        } finally {
            if (this.#transition === transition) {
                if (outcome !== undefined) {
                    if (outcome === null) this.#transition = null;
                    else this.commitLocation(outcome);
                    this.#syncButtons();
                } else if (!this.#isLoading) {
                    this.#transition = null;
                    this.#syncButtons();
                }
            }
        }
    }

    #commitTerminalLocation(location: TLocation): void {
        if (this.#locations.length === 0) {
            this.#locations = [location];
            this.#currentIndex = 0;
            this.#transition = null;
            return;
        }
        const transition = this.#transition;
        if (transition?.type === 'history' && transition.targetIndex !== null && this.#equals(transition.target, location)) {
            this.#currentIndex = transition.targetIndex;
            this.#transition = null;
            return;
        }
        const currentEntry = this.#locations[this.#currentIndex];
        if (currentEntry === undefined || !this.#equals(currentEntry, location)) {
            this.#locations = this.#locations.slice(0, this.#currentIndex + 1);
            this.#locations.push(location);
            this.#currentIndex = this.#locations.length - 1;
        }
        this.#transition = null;
    }

    #isBusy(): boolean {
        return this.#isLoading || this.#transition !== null;
    }

    #syncButtons(): void {
        const busy = this.#isBusy();
        const current = this.#locations[this.#currentIndex] ?? null;
        const availability = [
            { button: this.#buttons.home, available: current !== null && this.#home !== null && !this.#equals(current, this.#home) },
            { button: this.#buttons.up, available: current !== null && this.#parentOf(current) !== null },
            { button: this.#buttons.previous, available: this.#currentIndex > 0 },
            { button: this.#buttons.next, available: this.#currentIndex >= 0 && this.#currentIndex < this.#locations.length - 1 }
        ];
        for (const { button, available } of availability) {
            button.disabled = this.#disposed || !available;
            setAriaBusy(button, available && busy);
        }
    }
}

export { FileBrowserNavigationHistory };
export type { FileBrowserNavigationHistoryButtons, FileBrowserNavigationHistoryHost, FileBrowserNavigationHistoryOptions };
