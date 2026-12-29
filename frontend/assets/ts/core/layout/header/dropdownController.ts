/* SoAI - Shared layout dropdown controller [frontend/assets/ts/core/layout/header/dropdownController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setBackDismissal } from '@core/backDismissal.ts';
import { isPresenceExiting, prepareEnterWithPresence, requestPresenceEnter } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { drainCleanupStack, runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { hideCommandMenuPopover, observeCommandMenuViewport, positionCommandMenu, showCommandMenuPopover } from '@core/ui/commandMenuViewport.ts';
import { clearCommandMenuHeadings } from '@core/ui/commandMenuGroups.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { bindMenuDismissal } from '@core/menuDismissal.ts';

interface HeaderDropdownLifecycleHost {
    on: (target: EventTarget, event: string, handler: (event: Event) => void) => (() => void) | void;
}

interface HeaderDropdownControllerOptions {
    host: HeaderDropdownLifecycleHost;
    dropdownId: string;
    onOpenChange?: (open: boolean) => void;
}

const setHeaderDropdownState = (button: HTMLElement | null, isOpen: boolean): void => {
    if (button) {
        dom.setAttribute(button, 'aria-expanded', isOpen ? 'true' : 'false');
    }
};

const revealWithPresence = (element: HTMLElement, animate = true): void => {
    const reopening = isPresenceExiting(element);
    const start = prepareEnterWithPresence(element, reopening, true);
    if (!reopening) requestPresenceEnter(element, animate);
    element.classList.remove('u-hidden');
    start();
};

class HeaderDropdownController {
    readonly #host: HeaderDropdownLifecycleHost;
    readonly #dropdownId: string;
    readonly #onOpenChange;
    #button: HTMLElement | null = null;
    #dropdown: HTMLElement | null = null;
    #isOpen = false;
    #releaseViewport: (() => void) | null = null;
    #cleanups: Array<() => void> = [];

    constructor(options: HeaderDropdownControllerOptions) {
        this.#onOpenChange = options.onOpenChange;
        this.#host = options.host;
        this.#dropdownId = options.dropdownId;
    }

    attach(button: HTMLElement, dropdown: HTMLElement): void {
        this.reset();
        this.#button = button;
        this.#dropdown = dropdown;
        if (!dropdown.classList.contains('command-menu')) dropdown.setAttribute('data-presence', '');
        dropdown.setAttribute('data-presence-visual-only', '');
        dropdown.setAttribute('data-presence-atomic', '');
        this.#addCleanup(bindMenuDismissal({ documentRef: dropdown.ownerDocument, elements: () => [this.#button, this.#dropdown], isOpen: () => this.#isOpen || dropdown.matches(':popover-open'), dismiss: (reason) => this.hide(reason !== 'modal') }));
        this.#addCleanup(
            this.#host.on(dropdown, 'keydown', (event: Event) => {
                if (!(event instanceof KeyboardEvent) || event.key !== 'Escape') {
                    return;
                }
                event.preventDefault();
                event.stopPropagation();
                this.#dismiss();
            })
        );
        this.#addCleanup(
            this.#host.on(dom.getDocument(), 'keydown', (event: Event) => {
                if (!this.#isOpen || !(event instanceof KeyboardEvent) || event.key !== 'Escape') {
                    return;
                }
                event.preventDefault();
                this.#dismiss();
            })
        );
        setHeaderDropdownState(button, this.#isOpen);
    }

    reset(): void {
        if (this.#dropdown) {
            this.hide(false);
            this.#dropdown.removeAttribute('data-presence-atomic');
            this.#dropdown.removeAttribute('data-presence');
            setHeaderDropdownState(this.#button, false);
        }
        drainCleanupStack(this.#cleanups, (runtimeError) => {
            errorHandler.warn('Header', 'Dropdown binding cleanup failed', runtimeError);
        });
        this.#setOpen(false);
        this.#button = null;
        this.#dropdown = null;
    }

    isOpen(): boolean {
        return this.#isOpen;
    }

    show(): void {
        if (this.#isOpen) return;
        const dropdown = this.requireDropdown();
        if (!dropdown.classList.contains('command-menu')) {
            revealWithPresence(dropdown);
            this.#setOpen(true);
            return;
        }
        const button = this.requireButton();
        try {
            dropdown.classList.remove('u-hidden');
            showCommandMenuPopover(dropdown);
            if (!positionCommandMenu(dropdown, button)) {
                this.hide(false);
                return;
            }
            this.#releaseViewport = observeCommandMenuViewport(dropdown, () => {
                if (this.#isOpen && !positionCommandMenu(dropdown, button)) this.hide(false);
            });
            this.#setOpen(true);
            prepareEnterWithPresence(dropdown, true, true)();
        } catch (error) {
            const failures = [ensureError(error)];
            runCleanupStepCollectingFailure(() => this.hide(false), failures);
            throwCollectedCleanupFailures(failures);
        }
    }

    hide(animate = true): void {
        const dropdown = this.#dropdown;
        const wasOpen = this.#isOpen;
        this.#setOpen(false);
        const release = this.#releaseViewport;
        this.#releaseViewport = null;
        release?.();
        if (!dropdown || (!wasOpen && animate)) return;
        hideCommandMenuPopover(dropdown, animate, () => {
            dropdown.classList.add('u-hidden');
            clearCommandMenuHeadings(dropdown);
        });
    }

    readonly #dismiss = (): void => {
        this.hide();
        this.requireButton().focus({ preventScroll: true });
    };

    #setOpen(open: boolean): void {
        if (this.#isOpen === open) return;
        this.#isOpen = open;
        if (this.#dropdown) setBackDismissal(this.#dropdown, open ? this.#dismiss : null);
        setHeaderDropdownState(this.#button, open);
        this.#onOpenChange?.(open);
    }

    toggle(forceState: boolean | null = null): void {
        const shouldOpen = forceState === null ? !this.#isOpen : forceState;
        if (shouldOpen) {
            this.show();
            return;
        }
        this.hide();
    }

    private requireButton(): HTMLElement {
        if (!this.#button) {
            throw new Error(`Header dropdown "${this.#dropdownId}" button is unavailable`);
        }
        return this.#button;
    }

    private requireDropdown(): HTMLElement {
        if (!this.#dropdown) {
            throw new Error(`Header dropdown "${this.#dropdownId}" content is unavailable`);
        }
        return this.#dropdown;
    }

    #addCleanup(cleanup: (() => void) | void): void {
        if (typeof cleanup === 'function') {
            this.#cleanups.push(cleanup);
        }
    }
}

export { HeaderDropdownController, revealWithPresence, setHeaderDropdownState };
export type { HeaderDropdownLifecycleHost };
