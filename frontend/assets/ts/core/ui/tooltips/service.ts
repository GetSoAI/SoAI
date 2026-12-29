/* SoAI - Shared UI tooltips service [frontend/assets/ts/core/ui/tooltips/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getMutationObserverCtor } from '@core/environment/public.ts';
import { dom } from '@core/dom/dom.ts';
import { createDynamicStyleScope } from '@core/dom/dynamicStyles.ts';
import { syncAttributeValue, syncTextContent } from '@core/dom/patching.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { bindTooltipServiceEvents } from '@core/ui/tooltips/tooltipEventBindings.ts';
import { TOOLTIP_OVERFLOW_ATTRIBUTE, shouldSuppressOverflowTooltip } from '@core/ui/tooltips/tooltipOverflow.ts';
import { positionTooltipElement } from '@core/ui/tooltips/tooltipPositioning.ts';

type TooltipService = {
    initialize: () => void;
    teardown: () => void;
};

const TOOLTIP_ATTRIBUTE = 'data-tooltip';
const TOOLTIP_VISIBLE_CLASS = 'is-visible';
const TOOLTIP_SHOW_DELAY_MS = 1200;

const readTooltipText = (target: Element): string => {
    const raw = target.getAttribute(TOOLTIP_ATTRIBUTE) ?? (target.getAttribute(TOOLTIP_OVERFLOW_ATTRIBUTE) === 'text' ? target.textContent : null);
    return typeof raw === 'string' ? raw.trim() : '';
};

class TooltipServiceImpl implements TooltipService {
    #initialized = false;
    #resizeObserver: ResizeObserver | null = null;
    #contentObserver: MutationObserver | null = null;
    #resources = new ResourceTracker();
    #tooltipElement: HTMLDivElement | null = null;
    #activeTarget: Element | null = null;
    #pendingTarget: Element | null = null;
    #pendingTimerId: number | null = null;
    #isKeyboardModality = false;

    initialize(): void {
        if (this.#initialized) {
            return;
        }
        this.#initialized = true;

        try {
            const documentRef = dom.getDocument();
            const body = dom.getBody();
            const view = documentRef.defaultView;

            const tooltipElement = documentRef.createElement('div');
            tooltipElement.id = 'soai-ui-tooltip';
            tooltipElement.className = 'ui-tooltip';
            tooltipElement.setAttribute('role', 'tooltip');
            tooltipElement.setAttribute('aria-hidden', 'true');
            this.#tooltipElement = tooltipElement;
            this.#resources.track(createDynamicStyleScope(tooltipElement));
            body.appendChild(tooltipElement);

            bindTooltipServiceEvents({
                documentRef,
                view,
                resources: this.#resources,
                attributeName: TOOLTIP_ATTRIBUTE,
                shouldShowOnFocus: (target) => this.#shouldShowTooltipOnFocus(target),
                handleEnter: (target) => this.#handleEnter(target),
                handleLeave: (target, relatedCandidate) => this.#handleLeave(target, relatedCandidate),
                handleAttributeChanged: (target) => this.#handleTooltipAttributeChanged(target),
                handleResize: () => this.#refresh(),
                hide: () => this.hide(),
                setKeyboardModality: (isKeyboardModality) => {
                    this.#isKeyboardModality = isKeyboardModality;
                }
            });
        } catch (error) {
            this.teardown();
            throw ensureError(error);
        }
    }

    hide(): void {
        this.#clearPending();
        this.#resizeObserver?.disconnect();
        this.#contentObserver?.disconnect();
        this.#dismiss();
        this.#activeTarget = null;
    }

    #describe(text: string | null): void {
        const target = this.#activeTarget;
        const identifier = this.#tooltipElement?.id;
        if (!(target instanceof HTMLElement) || !identifier) return;
        const descriptions = (target.getAttribute('aria-describedby') ?? '').split(/\s+/u).filter((token) => token && token !== identifier);
        if (text && target.matches(':focus') && text !== target.getAttribute('aria-label') && text !== target.textContent?.trim()) descriptions.push(identifier);
        syncAttributeValue(target, 'aria-describedby', descriptions.join(' ') || null);
    }

    #dismiss(): void {
        const tooltipElement = this.#tooltipElement;
        if (!tooltipElement?.classList.contains(TOOLTIP_VISIBLE_CLASS)) return;
        this.#describe(null);
        tooltipElement.classList.remove(TOOLTIP_VISIBLE_CLASS);
        tooltipElement.setAttribute('aria-hidden', 'true');
    }

    teardown(): void {
        this.hide();
        const tooltipElement = this.#tooltipElement;
        if (tooltipElement) {
            tooltipElement.remove();
        }
        this.#resources.cleanup();
        this.#tooltipElement = null;
        this.#activeTarget = null;
        this.#initialized = false;
    }

    #shouldShowTooltipOnFocus(target: Element): boolean {
        if (!(target instanceof HTMLElement)) {
            return false;
        }
        return this.#isKeyboardModality;
    }

    #handleEnter(target: Element): void {
        if (this.#activeTarget === target || this.#pendingTarget === target) return;
        const immediate = this.#activeTarget !== null && this.#tooltipElement?.classList.contains(TOOLTIP_VISIBLE_CLASS);
        this.hide();
        if (!readTooltipText(target)) return;
        if (immediate) this.#activate(target);
        else this.#scheduleShow(target);
    }

    #handleLeave(leavingTarget: Element, relatedCandidate: EventTarget | null): void {
        if (relatedCandidate instanceof Node && leavingTarget.contains(relatedCandidate)) {
            return;
        }
        if (this.#activeTarget === leavingTarget) {
            this.hide();
            return;
        }
        if (this.#pendingTarget === leavingTarget) {
            this.#clearPending();
        }
    }

    #handleTooltipAttributeChanged(target: Element): void {
        if (target !== this.#activeTarget && target !== this.#pendingTarget) {
            return;
        }
        if (!readTooltipText(target)) this.hide();
        else if (target === this.#activeTarget) this.#refresh();
    }

    #activate(target: Element): void {
        this.#clearPending();
        this.#activeTarget = target;
        if (typeof ResizeObserver === 'function') {
            this.#resizeObserver ??= new ResizeObserver(() => this.#refresh());
            this.#resizeObserver.observe(target);
        }
        const MutationObserverCtor = getMutationObserverCtor();
        this.#contentObserver ??= new MutationObserverCtor(() => this.#refresh());
        this.#contentObserver.observe(target, { childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: [TOOLTIP_OVERFLOW_ATTRIBUTE, 'hidden', 'class', 'aria-label', 'aria-busy'] });
        this.#refresh();
    }

    #refresh(): void {
        const target = this.#activeTarget;
        const tooltipElement = this.#tooltipElement;
        if (!target || !tooltipElement) return;
        const text = readTooltipText(target);
        if (!target.isConnected || !text || target.closest('[hidden], [inert], .u-hidden') || target.ownerDocument.defaultView?.getComputedStyle(target).visibility === 'hidden') {
            this.hide();
            return;
        }
        if (shouldSuppressOverflowTooltip(target, text)) {
            this.#dismiss();
            return;
        }
        syncTextContent(tooltipElement, text);
        positionTooltipElement({ target, tooltipElement });
        tooltipElement.classList.add(TOOLTIP_VISIBLE_CLASS);
        syncAttributeValue(tooltipElement, 'aria-hidden', 'false');
        this.#describe(text);
    }

    #scheduleShow(target: Element): void {
        this.#clearPending();
        const tooltipElement = this.#tooltipElement;
        const view = target.ownerDocument.defaultView;
        if (!tooltipElement || !view) {
            return;
        }
        this.#pendingTarget = target;
        this.#pendingTimerId = view.setTimeout(() => {
            const pendingTarget = this.#pendingTarget;
            if (!pendingTarget || pendingTarget !== target) {
                return;
            }
            this.#activate(target);
        }, TOOLTIP_SHOW_DELAY_MS);
    }

    #clearPending(): void {
        const activeTimerId = this.#pendingTimerId;
        const target = this.#pendingTarget;
        if (activeTimerId === null || !target) {
            this.#pendingTimerId = null;
            this.#pendingTarget = null;
            return;
        }
        const view = target.ownerDocument.defaultView;
        if (view) {
            view.clearTimeout(activeTimerId);
        }
        this.#pendingTimerId = null;
        this.#pendingTarget = null;
    }
}

const createTooltipService = (): TooltipService => new TooltipServiceImpl();

export { createTooltipService };
export type { TooltipService };
