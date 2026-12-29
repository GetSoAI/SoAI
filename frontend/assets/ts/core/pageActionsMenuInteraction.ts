/* SoAI - Scoped action menu event classification and dismissal [frontend/assets/ts/core/pageActionsMenuInteraction.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isAvailableFocusTarget } from '@core/dom/focusTarget.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { bindMenuDismissal } from '@core/menuDismissal.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';

interface PageActionsMenuHost {
    on(target: EventTarget, event: string, handler: EventListener, options?: AddEventListenerOptions): (() => void) | void;
}

type PageActionsMenuInteraction = 'ignore' | 'keep' | 'dismiss';

const COMMAND_CHANGE_SELECTOR = '[data-page-actions-menu-close-on-change="true"]';

const canFocusPageActionsControl = (control: HTMLElement): boolean => {
    if (!control.isConnected || !isAvailableFocusTarget(control) || control.matches('[aria-disabled="true"], [data-toggle-disabled="true"]')) return false;
    for (let ancestor: HTMLElement | null = control; ancestor !== null; ancestor = ancestor.parentElement) {
        const style = getComputedStyleStrict(ancestor);
        if (style.display === 'none' || style.visibility === 'hidden') return false;
    }
    return true;
};

const focusFirstPageActionsControl = (menu: HTMLElement): boolean => {
    const target = dom.resolveAll('button, input, select, a[href], [tabindex="0"]', menu).find((element): element is HTMLElement => element instanceof HTMLElement && canFocusPageActionsControl(element));
    if (target === undefined) return false;
    target.focus({ preventScroll: true });
    return true;
};

const classifyPageActionsMenuInteraction = (menu: HTMLElement, event: Event): PageActionsMenuInteraction => {
    if (!(event.target instanceof Element) || (event instanceof MouseEvent && event.button !== 0)) return 'ignore';
    const control = event.target.closest('button, a[href], input, textarea, select, [contenteditable], [role="button"], [role="tab"], [role="switch"]');
    if (!(control instanceof HTMLElement) || !menu.contains(control)) return 'ignore';
    if (control.matches(':disabled, [aria-disabled="true"], [data-toggle-disabled="true"]') || control.closest('[inert]')) return 'ignore';
    const keepOpen = control.closest('[data-page-actions-menu-keep-open="true"]');
    if (keepOpen && menu.contains(keepOpen)) return 'keep';
    if (event.type === 'change') return control.matches(COMMAND_CHANGE_SELECTOR) ? 'dismiss' : 'keep';
    if (control.matches('input, textarea, select, [contenteditable], [aria-pressed], [role="radio"], [role="tab"], [role="switch"]') || control.closest('.searchbar-container')) return 'keep';
    return 'dismiss';
};

const bindPageActionsMenuInteraction = (options: { host: PageActionsMenuHost; wrapper: HTMLElement; menu: HTMLElement; triggerSelector: string; isOpen(): boolean; openGeneration(): number; toggle(trigger: HTMLElement): void; dismiss(restoreFocus: boolean, immediate?: boolean): void }): (() => void) => {
    const { host, wrapper, menu } = options;
    const view = wrapper.ownerDocument.defaultView;
    if (!view) throw new Error('Menu interaction requires a document window');
    const cleanups: Array<() => void> = [];
    const pendingDismissals = new Map<Event, { generation: number; timer: number }>();
    const cleanup = (): void => {
        for (const dismissal of pendingDismissals.values()) view.clearTimeout(dismissal.timer);
        pendingDismissals.clear();
        const failures: Error[] = [];
        for (const release of cleanups.splice(0).reverse()) runCleanupStepCollectingFailure(release, failures);
        throwCollectedCleanupFailures(failures);
    };
    const dismissCommand = (event: Event): void => {
        const dismissal = pendingDismissals.get(event);
        pendingDismissals.delete(event);
        if (dismissal) view.clearTimeout(dismissal.timer);
        if (options.isOpen() && dismissal?.generation === options.openGeneration()) options.dismiss(true);
    };
    const capture = (event: Event): void => {
        if (!options.isOpen() || classifyPageActionsMenuInteraction(menu, event) !== 'dismiss') return;
        pendingDismissals.set(event, { generation: options.openGeneration(), timer: view.setTimeout(() => dismissCommand(event), 0) });
    };
    const activate = (event: Event): void => {
        if (!menu.isConnected) {
            cleanup();
            return;
        }
        if (event.type === 'click' && event.target instanceof Element && (!(event instanceof MouseEvent) || event.button === 0)) {
            const trigger = event.target.closest(options.triggerSelector);
            if (trigger instanceof HTMLElement && wrapper.contains(trigger)) {
                if (!wrapper.classList.contains('page-actions--dropdown')) {
                    cleanup();
                    return;
                }
                event.preventDefault();
                event.stopPropagation();
                options.toggle(trigger);
                return;
            }
        }
        dismissCommand(event);
    };
    const dismissEscape = (event: Event): void => {
        if (!(event instanceof KeyboardEvent) || event.key !== 'Escape' || event.defaultPrevented || !options.isOpen()) return;
        const documentRef = wrapper.ownerDocument;
        const inMenu = (target: EventTarget | null): boolean => target instanceof Node && (wrapper.contains(target) || menu.contains(target));
        if (!inMenu(event.target) && !inMenu(documentRef.activeElement)) return;
        event.preventDefault();
        event.stopPropagation();
        options.dismiss(true);
    };
    try {
        for (const target of wrapper.contains(menu) ? [wrapper] : [wrapper, menu]) {
            for (const [type, listener, eventOptions] of [
                ['click', capture, { capture: true }],
                ['change', capture, { capture: true }],
                ['click', activate, undefined],
                ['change', activate, undefined],
                ['keydown', dismissEscape, undefined]
            ] satisfies readonly (readonly [string, EventListener, AddEventListenerOptions | undefined])[]) {
                const release = host.on(target, type, listener, eventOptions);
                if (release) cleanups.push(release);
            }
        }
        const releaseEscape = host.on(wrapper.ownerDocument, 'keydown', dismissEscape);
        if (releaseEscape) cleanups.push(releaseEscape);
        cleanups.push(bindMenuDismissal({ documentRef: wrapper.ownerDocument, elements: () => [menu, dom.resolve(options.triggerSelector, wrapper)], isOpen: () => options.isOpen() || menu.matches(':popover-open'), dismiss: (reason) => options.dismiss(false, reason === 'modal') }));
    } catch (error) {
        const failures = [ensureError(error)];
        runCleanupStepCollectingFailure(cleanup, failures);
        throwCollectedCleanupFailures(failures);
    }
    return cleanup;
};

export { bindPageActionsMenuInteraction, canFocusPageActionsControl, classifyPageActionsMenuInteraction, focusFirstPageActionsControl };
export type { PageActionsMenuHost, PageActionsMenuInteraction };
