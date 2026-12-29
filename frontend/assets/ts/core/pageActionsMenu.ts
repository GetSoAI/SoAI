/* SoAI - Shared frontend page actions menu [frontend/assets/ts/core/pageActionsMenu.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setBackDismissal } from '@core/backDismissal.ts';
import { exitWithPresence, prepareEnterWithPresence } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { measureUiViewport, measureViewportBox } from '@core/layout/elementGeometry.ts';
import { isPagePaneHeaderResizing } from '@core/layout/paneRelayout.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { bindPageActionsMenuInteraction, canFocusPageActionsControl, focusFirstPageActionsControl, type PageActionsMenuHost } from '@core/pageActionsMenuInteraction.ts';
import { orderPageActionsMenu, reorderPageActionsMenuChildren } from '@core/pageActionsMenuOrder.ts';
import { measureOpenToolbarWidth, requiredToolbarWidth } from '@core/pageActionsToolbarFit.ts';
import { clearCommandMenuHeadings } from '@core/ui/commandMenuGroups.ts';
import { hideCommandMenuPopover, observeCommandMenuViewport, positionCommandMenu, showCommandMenuPopover } from '@core/ui/commandMenuViewport.ts';
import { bindCommandMenuSelects, resolveInlineCommandMenuFocus } from '@core/ui/dropdown/commandMenuSelect.ts';
import { isHTMLElement, isNumber } from '@core/typeGuards.ts';

const DEFAULT_BREAKPOINT = 1024;
const INLINE_HEADER_MIN_WIDTH = 640;
const EXTENDED_BREAKPOINT = 1400;
const FIT_RECOVERY_ROOM_PX = 24;
const CLASS_OPEN = 'page-actions__menu--open';
const CLASS_DROPDOWN = 'page-actions--dropdown';

interface PageActionsMenuOptions {
    host: PageActionsMenuHost;
    breakpoint?: number;
    sidebarStateProvider?: () => boolean;
    selectors?: Partial<{ wrapper: string; trigger: string; menu: string }>;
    alwaysDropdown?: boolean;
    onCollapsedChange?: (collapsed: boolean) => void;
    onBeforeShow?: (menuManager: PageActionsMenuManager) => void;
    onHide?: (menuManager: PageActionsMenuManager) => void;
}

export class PageActionsMenuManager {
    readonly #options: PageActionsMenuOptions;
    readonly #breakpoint: number;
    readonly #selectors: { wrapper: string; trigger: string; menu: string };
    #wrapper: HTMLElement | null = null;
    #menu: HTMLElement | null = null;
    #menuHost: HTMLElement | null = null;
    #isOpen = false;
    #openGeneration = 0;
    #collapsed: boolean | null = null;
    #pendingCollapsed: boolean | null = null;
    #modeGeneration = 0;
    #modeExit: HTMLElement | null = null;
    #interactionCleanup: (() => void) | null = null;
    #positionCleanup: (() => void) | null = null;
    #selectCleanup: (() => void) | null = null;
    #openHeaderWidth: number | null = null;
    #toolbarChildren: Element[] | null = null;

    constructor(options: PageActionsMenuOptions) {
        this.#options = options;
        this.#breakpoint = isNumber(options.breakpoint) && options.breakpoint > 0 ? options.breakpoint : DEFAULT_BREAKPOINT;
        this.#selectors = { wrapper: options.selectors?.wrapper ?? '.page-actions', trigger: options.selectors?.trigger ?? '.page-actions__trigger', menu: options.selectors?.menu ?? '.page-actions__menu' };
    }

    initialize(container: HTMLElement | null, menuHost: HTMLElement | null = null): boolean {
        if (!isHTMLElement(container)) return false;
        const wrapper = dom.resolve(this.#selectors.wrapper, container);
        if (!isHTMLElement(wrapper)) return false;
        const trigger = dom.resolve(this.#selectors.trigger, wrapper);
        const menu = dom.resolve(this.#selectors.menu, menuHost ?? wrapper);
        if (!(isHTMLElement(trigger) && isHTMLElement(menu))) return false;
        if (this.#wrapper === wrapper && this.#menu === menu && wrapper.classList.contains(CLASS_DROPDOWN) === this.#collapsed) {
            trigger.setAttribute('aria-expanded', String(this.#isOpen));
            return true;
        }
        this.dispose();
        this.#wrapper = wrapper;
        this.#menu = menu;
        this.#menuHost = menuHost;
        menu.setAttribute('data-presence-visual-only', '');
        trigger.setAttribute('data-presence-visual-only', '');
        try {
            this.#interactionCleanup = bindPageActionsMenuInteraction({
                host: this.#options.host,
                wrapper,
                menu,
                triggerSelector: this.#selectors.trigger,
                isOpen: () => this.#isOpen,
                openGeneration: () => this.#openGeneration,
                toggle: () => this.toggle(),
                dismiss: (restoreFocus, immediate = false) => {
                    const active = wrapper.ownerDocument.activeElement;
                    const ownedFocus = active instanceof Node && (menu.contains(active) || active === this.#resolveTrigger());
                    this.hide(!immediate);
                    if (restoreFocus && ownedFocus) this.#focusTrigger();
                }
            });
            this.#commitDropdownState(this.#options.alwaysDropdown === true || this.#shouldShowDropdown());
        } catch (error) {
            const failures = [ensureError(error)];
            runCleanupStepCollectingFailure(() => this.dispose(), failures);
            throwCollectedCleanupFailures(failures);
        }
        return true;
    }

    #shouldShowDropdown(): boolean {
        const wrapper = this.#wrapper;
        if (!wrapper) return false;
        const controls = Array.from(this.#menu?.children ?? []).filter((control) => !control.matches('.u-hidden, .u-invisible, [hidden]'));
        if (controls.length === 0) return false;
        const width = measureUiViewport(wrapper).width;
        if (wrapper.closest('.page-header')) {
            if (width < INLINE_HEADER_MIN_WIDTH && controls.some((control) => !control.matches('.page-header-search'))) return true;
            return this.#expandedMenuDoesNotFit();
        }
        if (width <= this.#breakpoint) return true;
        if (width <= EXTENDED_BREAKPOINT && this.#options.sidebarStateProvider) {
            return this.#options.sidebarStateProvider();
        }
        return false;
    }

    #resolveTitleSection(): HTMLElement | null {
        const pageHeader = this.#wrapper?.closest('.page-header');
        const titleSection = pageHeader ? dom.resolve('.page-header-title-section', pageHeader) : null;
        return titleSection instanceof HTMLElement ? titleSection : null;
    }

    #toolbarWrapsBelowTitle(): boolean {
        const titleSection = this.#resolveTitleSection();
        if (!this.#wrapper || !titleSection) return false;
        const title = measureViewportBox(titleSection);
        return title.height > 0 && measureViewportBox(this.#wrapper).top >= title.bottom;
    }

    #expandedMenuDoesNotFit(): boolean {
        const wrapper = this.#wrapper;
        const menu = this.#menu;
        const pageHeader = wrapper?.closest('.page-header');
        const titleSection = this.#resolveTitleSection();
        if (!(wrapper && menu && pageHeader instanceof HTMLElement && titleSection)) {
            return false;
        }
        const wasCollapsed = wrapper.classList.contains(CLASS_DROPDOWN);
        const availableWidth = Math.floor(pageHeader.clientWidth);
        if (menu.matches(':popover-open')) {
            if (this.#openHeaderWidth === availableWidth) return true;
            this.#openHeaderWidth = availableWidth;
            return measureOpenToolbarWidth(pageHeader) + FIT_RECOVERY_ROOM_PX > availableWidth;
        }
        if (wasCollapsed) wrapper.classList.remove(CLASS_DROPDOWN);
        try {
            const recoveryRoom = wasCollapsed ? FIT_RECOVERY_ROOM_PX : 0;
            return requiredToolbarWidth(pageHeader, titleSection, menu) + recoveryRoom > availableWidth;
        } finally {
            if (wasCollapsed) wrapper.classList.add(CLASS_DROPDOWN);
        }
    }

    updateDropdownState(): void {
        if (!this.#wrapper) return;
        if (this.#modeExit && (this.#wrapper.closest('[data-presence-suspended]') || isPagePaneHeaderResizing(this.#wrapper))) this.#cancelModeTransition(false);
        if (this.#options.alwaysDropdown !== true) this.#commitDropdownState(this.#shouldShowDropdown());
        this.#syncMenuPosition();
    }

    #cancelModeTransition(animate: boolean): void {
        this.#modeGeneration += 1;
        const outgoing = this.#modeExit;
        this.#modeExit = null;
        this.#pendingCollapsed = null;
        if (outgoing) prepareEnterWithPresence(outgoing, animate, true)();
        this.#menu?.removeAttribute('data-presence-atomic');
    }

    #commitDropdownState(collapsed: boolean): void {
        const wrapper = this.#wrapper;
        const menu = this.#menu;
        if (!wrapper || !menu || this.#pendingCollapsed === collapsed) return;
        if (this.#collapsed === collapsed) {
            if (this.#modeExit) this.#cancelModeTransition(true);
            return;
        }
        this.#cancelModeTransition(false);
        const generation = this.#modeGeneration;
        const initialized = this.#collapsed !== null;
        const animate = initialized && !isPagePaneHeaderResizing(wrapper);
        const trigger = this.#resolveTrigger();
        const active = wrapper.ownerDocument.activeElement;
        const activeInActions = active instanceof HTMLElement && (menu.contains(active) || active === trigger);
        const inlineFocus = !collapsed && activeInActions ? resolveInlineCommandMenuFocus(menu, active) : null;
        const wasOpen = this.#isOpen;
        this.#pendingCollapsed = collapsed;
        if (!collapsed) this.hide(false);
        const complete = (): void => {
            if (generation !== this.#modeGeneration || this.#wrapper !== wrapper) return;
            this.#modeExit = null;
            this.#pendingCollapsed = null;
            this.#collapsed = collapsed;
            const focusedControl = menu.contains(menu.ownerDocument.activeElement) ? menu.ownerDocument.activeElement : null;
            if (collapsed) this.#toolbarChildren = Array.from(menu.children);
            else this.#restoreToolbarOrder();
            menu.removeAttribute('data-presence-atomic');
            wrapper.classList.toggle(CLASS_DROPDOWN, collapsed);
            this.#menuHost?.classList.toggle(CLASS_DROPDOWN, collapsed);
            const incoming = collapsed ? trigger : menu;
            if (animate && incoming) prepareEnterWithPresence(incoming, true, true)();
            this.#options.onCollapsedChange?.(collapsed);
            if (collapsed) orderPageActionsMenu(menu);
            if (focusedControl instanceof HTMLElement && focusedControl !== wrapper.ownerDocument.activeElement && canFocusPageActionsControl(focusedControl)) focusedControl.focus({ preventScroll: true });
            if (inlineFocus && canFocusPageActionsControl(inlineFocus)) inlineFocus.focus({ preventScroll: true });
            else if (activeInActions && !canFocusPageActionsControl(active)) {
                if (collapsed) this.#focusTrigger();
                else focusFirstPageActionsControl(menu);
            }
        };
        const outgoing = this.#collapsed ? trigger : menu;
        if (animate && !wasOpen && outgoing && outgoing.getClientRects().length > 0 && !(outgoing === menu && this.#toolbarWrapsBelowTitle())) {
            this.#modeExit = outgoing;
            if (outgoing === menu) menu.setAttribute('data-presence-atomic', '');
            exitWithPresence(outgoing, null, complete);
        } else complete();
    }

    show(): void {
        const menu = this.#menu;
        const trigger = this.#resolveTrigger();
        if (!menu || !trigger || !this.#wrapper?.classList.contains(CLASS_DROPDOWN) || this.#isOpen) return;
        this.#options.onBeforeShow?.(this);
        clearCommandMenuHeadings(menu);
        orderPageActionsMenu(menu);
        this.#isOpen = true;
        this.#openHeaderWidth = this.#wrapper.closest('.page-header')?.clientWidth ?? null;
        this.#openGeneration += 1;
        try {
            menu.classList.add('command-menu', CLASS_OPEN);
            showCommandMenuPopover(menu);
            trigger.setAttribute('aria-expanded', 'true');
            this.#selectCleanup?.();
            this.#selectCleanup = bindCommandMenuSelects(menu, () => this.#syncMenuPosition(true));
            this.#syncMenuPosition();
            if (!this.#isOpen) return;
            menu.setAttribute('data-presence-atomic', '');
            prepareEnterWithPresence(menu, true, true)();
            menu.removeAttribute('data-presence-atomic');
            this.#positionCleanup = observeCommandMenuViewport(menu, this.#syncMenuPosition);
            setBackDismissal(menu, () => {
                this.hide();
                this.#focusTrigger();
            });
            if (this.#menuHost !== null) focusFirstPageActionsControl(menu);
            else if (menu.ownerDocument.activeElement === menu.ownerDocument.body) this.#focusTrigger();
        } catch (error) {
            const failures = [ensureError(error)];
            runCleanupStepCollectingFailure(() => this.hide(false), failures);
            throwCollectedCleanupFailures(failures);
        }
    }

    hide(animate = true): void {
        const menu = this.#menu;
        if (!menu) return;
        const wasOpen = this.#isOpen;
        this.#isOpen = false;
        setBackDismissal(menu, null);
        this.#openHeaderWidth = null;
        this.#resolveTrigger()?.setAttribute('aria-expanded', 'false');
        const releasePosition = this.#positionCleanup;
        this.#positionCleanup = null;
        releasePosition?.();
        if (animate && !wasOpen) return;
        hideCommandMenuPopover(menu, animate, () => {
            const visible = menu.classList.contains(CLASS_OPEN);
            menu.classList.remove('command-menu', CLASS_OPEN);
            this.#selectCleanup?.();
            this.#selectCleanup = null;
            clearCommandMenuHeadings(menu);
            menu.removeAttribute('data-presence-atomic');
            if (visible) this.#options.onHide?.(this);
        });
    }

    toggle(): void {
        if (this.#isOpen) this.hide();
        else this.show();
    }

    dispose(): void {
        const release = this.#interactionCleanup;
        this.#interactionCleanup = null;
        const failures: Error[] = [];
        runCleanupStepCollectingFailure(() => this.#cancelModeTransition(false), failures);
        runCleanupStepCollectingFailure(() => this.hide(false), failures);
        runCleanupStepCollectingFailure(() => release?.(), failures);
        this.#restoreToolbarOrder();
        this.#wrapper?.classList.remove(CLASS_DROPDOWN);
        this.#menuHost?.classList.remove(CLASS_DROPDOWN);
        this.#wrapper = null;
        this.#menu = null;
        this.#menuHost = null;
        this.#collapsed = null;
        throwCollectedCleanupFailures(failures);
    }

    #restoreToolbarOrder(): void {
        const menu = this.#menu;
        if (menu && this.#toolbarChildren) reorderPageActionsMenuChildren(menu, this.#toolbarChildren);
        this.#toolbarChildren = null;
    }

    #resolveTrigger(): HTMLElement | null {
        const candidate = this.#wrapper ? dom.resolve(this.#selectors.trigger, this.#wrapper) : null;
        return candidate instanceof HTMLElement ? candidate : null;
    }

    #focusTrigger(): void {
        const trigger = this.#resolveTrigger();
        if (trigger && canFocusPageActionsControl(trigger)) trigger.focus({ preventScroll: true });
    }

    readonly #syncMenuPosition = (preservePlacement = false): void => {
        const menu = this.#menu;
        const trigger = this.#resolveTrigger();
        if (menu && trigger && this.#isOpen && !positionCommandMenu(menu, trigger, { preservePlacement })) this.hide(false);
    };
}
