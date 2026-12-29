/* SoAI - Studio count choices fitted to the composer row [frontend/assets/ts/pages/studio/controllers/CountChoicesController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { reconcilePresenceList } from '@core/animations/presence/public.ts';
import { measureElementBorderBoxDimensions, measureLayoutContentDimensions } from '@core/layout/elementGeometry.ts';
import { EMPTY_UI_HTML } from '@core/security/uiHtml.ts';
import { renderChoiceChipButtons } from '@core/ui/controls/choicechips/view.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import { optionalStudioChild } from '@pages/studio/dom.ts';
import { countChoices } from '@pages/studio/rendering/composerSizeFieldsWidget.ts';
import { STUDIO_MAX_TOTAL_IMAGES } from '@pages/studio/state/selectorsDomain.ts';

class CountChoicesController {
    readonly #host: StudioPageHost;
    #observer: ResizeObserver | null = null;
    #group: HTMLElement | null = null;
    #capacity: number | null = null;

    constructor(host: StudioPageHost) {
        this.#host = host;
    }

    sync(): void {
        const group = optionalStudioChild(this.#host.ui.fields, '.studio-image-count-choices', HTMLElement);
        if (group === this.#group) return;
        this.dispose();
        if (group === null) return;
        this.#group = group;
        const view = this.#host.documentRef.defaultView;
        const first = optionalStudioChild(group, '[data-choice-value="1"]', HTMLButtonElement);
        const custom = optionalStudioChild(group, '[data-choice-value="custom"]', HTMLButtonElement);
        if (!view?.ResizeObserver || first === null || custom === null) return;
        const observer = new view.ResizeObserver(() => {
            if (this.#group !== group || !this.#host.isCurrent()) return;
            const rowWidth = measureLayoutContentDimensions(group).width;
            const step = measureElementBorderBoxDimensions(first).width + Number.parseFloat(view.getComputedStyle(group).columnGap);
            if (rowWidth <= 0 || step <= 0 || !Number.isFinite(step)) return;
            const available = rowWidth - measureElementBorderBoxDimensions(custom).width;
            const capacity = Math.max(1, Math.min(STUDIO_MAX_TOTAL_IMAGES, Math.floor(available / step)));
            if (capacity === this.#capacity) return;
            this.#capacity = capacity;
            const active = this.#host.documentRef.activeElement;
            const restoreFocus = active instanceof HTMLButtonElement && group.contains(active) && Number(active.dataset['choiceValue']) > capacity;
            this.#render(group, capacity);
            if (restoreFocus) custom.focus({ preventScroll: true });
        });
        this.#observer = observer;
        observer.observe(group);
        observer.observe(first);
        observer.observe(custom);
    }

    #render(group: HTMLElement, capacity: number): void {
        reconcilePresenceList({
            list: group,
            rowsHtml: renderChoiceChipButtons(countChoices(this.#host.state, capacity)),
            emptyStateHtml: EMPTY_UI_HTML,
            stripeRows: false,
            resolveRowKey: (button) => button.dataset['choiceValue'] ?? null
        });
    }

    dispose(): void {
        this.#observer?.disconnect();
        this.#observer = null;
        this.#group = null;
        this.#capacity = null;
    }
}

export { CountChoicesController };
