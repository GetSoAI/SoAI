/* SoAI - Studio Results, History and Tasks view switching [frontend/assets/ts/pages/studio/controllers/ViewController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { monotonicEpochMs } from '@core/time/clock.ts';
import { addRootScroll, readRootPosition, resolveCollectionScrollRoot } from '@core/data/boundedcollectionrenderer/scrollRoot.ts';
import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { requireRootHTMLElement } from '@core/dom/typedElementResolver.ts';
import { ClockTicker } from '@core/time/clockTicker.ts';
import { syncSegmentedControl } from '@core/ui/controls/segmentedcontrol/view.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioView } from '@pages/studio/contracts/sessionDomain.ts';
import { optionalStudioChild } from '@pages/studio/dom.ts';

type StudioViewListener = (view: StudioView) => void;

interface StudioClockSurface {
    wantsClock(): boolean;
    updateClock(now: number): void;
}

interface StudioViewClock {
    results(): StudioClockSurface;
    tasks(): StudioClockSurface;
}

class ViewController {
    readonly #host: StudioPageHost;
    readonly #listeners = new Set<StudioViewListener>();

    readonly #clock: ClockTicker;
    readonly #surfaces: StudioViewClock;

    constructor(host: StudioPageHost, surfaces: StudioViewClock) {
        this.#host = host;
        this.#surfaces = surfaces;
        this.#clock = new ClockTicker({
            timers: { setTimer: this.#host.setTimer, clearTimer: this.#host.clearTimer },
            getCadence: () => (this.#clockSurface()?.wantsClock() === true ? 'second' : null),
            onTick: () => this.#clockSurface()?.updateClock(monotonicEpochMs())
        });
    }

    #clockSurface(): StudioClockSurface | null {
        const view = this.#host.state.view;
        return this.#host.isCurrent() && view !== 'history' ? this.#surfaces[view]() : null;
    }

    readonly syncClock = (): void => {
        if (this.#clockSurface()?.wantsClock() === true) this.#clock.start();
        else this.#clock.stop();
    };

    dispose(): void {
        this.#clock.stop();
        this.#listeners.clear();
    }

    onRender(listener: StudioViewListener): void {
        this.#listeners.add(listener);
    }

    render(): void {
        const { state, ui } = this.#host;
        const view = state.view;
        syncSegmentedControl(requireRootHTMLElement(ui.section, '[data-segmented="view"]', 'Studio view switch'), view);
        syncAttributeValue(ui.panelResults, 'hidden', view === 'results' ? null : '');
        syncAttributeValue(ui.panelHistory, 'hidden', view === 'history' ? null : '');
        syncAttributeValue(ui.panelTasks, 'hidden', view === 'tasks' ? null : '');
        for (const chrome of [ui.searchHost, ui.historyFilters, ui.historyTools]) setPresenceHidden(chrome, view !== 'history', { visualOnly: true });
        syncAttributeValue(ui.resultsHeader, 'data-view', view);
        const root = resolveCollectionScrollRoot(ui.stageScroll);
        const savedScroll = state.viewScroll[view] ?? (root === ui.stageScroll ? 0 : undefined);
        if (savedScroll !== undefined) addRootScroll(root, savedScroll - readRootPosition(root));
        for (const listener of this.#listeners) listener(view);
        this.syncClock();
    }

    set(view: StudioView, focus = false): void {
        const { state, ui } = this.#host;
        if (state.view === view) {
            if (focus) optionalStudioChild(ui.section, `#studio-view-${view}`, HTMLElement)?.focus({ preventScroll: true });
            return;
        }
        state.viewScroll[state.view] = readRootPosition(resolveCollectionScrollRoot(ui.stageScroll));
        state.view = view;
        this.render();
        if (focus) optionalStudioChild(ui.section, `#studio-view-${view}`, HTMLElement)?.focus({ preventScroll: true });
    }
}

export { ViewController };
