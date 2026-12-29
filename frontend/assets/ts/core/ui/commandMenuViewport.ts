/* SoAI - Top-layer command menu viewport and positioning [frontend/assets/ts/core/ui/commandMenuViewport.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { exitWithPresence, prepareEnterWithPresence } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import type { GeometryBox } from '@core/layout/elementGeometry.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { PANE_RELAYOUT_EVENT } from '@core/layout/paneRelayout.ts';
import { clearPageActionsMenuPosition, measurePageActionsMenuBounds, MENU_VIEWPORT_GAP_PX, syncPageActionsMenuPosition } from '@core/pageActionsMenuPosition.ts';
import { canFocusPageActionsControl } from '@core/pageActionsMenuInteraction.ts';
import { syncCommandMenuHeadings } from '@core/ui/commandMenuGroups.ts';

const showCommandMenuPopover = (menu: HTMLElement): void => {
    if (menu.matches(':popover-open')) return;
    menu.popover = 'manual';
    menu.showPopover();
};

const hideCommandMenuPopover = (menu: HTMLElement, animate: boolean, afterHide: () => void): void => {
    const complete = (): void => {
        if (menu.matches(':popover-open')) menu.hidePopover();
        menu.removeAttribute('popover');
        clearPageActionsMenuPosition(menu);
        dom.setStyle(menu, '--command-menu-origin-x', null);
        dom.setStyle(menu, '--command-menu-anchor-y', null);
        menu.removeAttribute('data-command-menu-above');
        afterHide();
    };
    if (animate) {
        menu.setAttribute('data-presence-atomic', '');
        exitWithPresence(menu, null, complete);
    } else {
        prepareEnterWithPresence(menu, false)();
        complete();
    }
};

interface CommandMenuPositionOptions {
    readonly preservePlacement?: boolean;
    readonly alignment?: 'start';
    readonly clampBounds?: (bounds: GeometryBox) => GeometryBox;
}

const positionCommandMenu = (menu: HTMLElement, trigger: HTMLElement, options: CommandMenuPositionOptions = {}): boolean => {
    if (!menu.isConnected || !menu.matches(':popover-open') || !canFocusPageActionsControl(trigger)) return false;
    const preservePlacement = options.preservePlacement === true;
    const viewportBounds = measurePageActionsMenuBounds(trigger);
    const bounds = options.clampBounds?.(viewportBounds) ?? viewportBounds;
    if (bounds.width <= MENU_VIEWPORT_GAP_PX * 2 || bounds.height <= MENU_VIEWPORT_GAP_PX * 2) return false;
    if (menu.getAttribute('role') !== 'listbox') syncCommandMenuHeadings(menu);
    const placement = syncPageActionsMenuPosition(menu, trigger, {
        bounds,
        constrainHeight: true,
        ...((options.alignment === 'start' || trigger instanceof HTMLSelectElement) && { alignment: 'start' }),
        ...(preservePlacement && { placement: menu.hasAttribute('data-command-menu-above') ? 'above' : 'below' })
    });
    dom.setStyle(menu, '--command-menu-origin-x', `${String(placement.originX)}px`);
    dom.setStyle(menu, '--command-menu-anchor-y', `${String(placement.anchorY)}px`);
    menu.toggleAttribute('data-command-menu-above', placement.opensAbove);
    dom.flush();
    return true;
};

const observeCommandMenuViewport = (menu: HTMLElement, sync: () => void): (() => void) => {
    const view = menu.ownerDocument.defaultView;
    if (!view) throw new Error('Command menu viewport requires a document window');
    let frame: number | null = null;
    const schedule = (): void => {
        if (frame !== null) return;
        frame = view.requestAnimationFrame(() => {
            frame = null;
            sync();
        });
    };
    const syncOutsideScroll = (event: Event): void => {
        if (event.target instanceof Node && menu.contains(event.target)) return;
        schedule();
    };
    const closeOutsideOwner = (event: Event): void => {
        if (event instanceof ToggleEvent && event.newState === 'closed') schedule();
    };
    const viewport = view.visualViewport;
    const release = bindEventGroup([{ target: menu.ownerDocument, type: 'scroll', listener: syncOutsideScroll, options: { capture: true, passive: true } }, { target: menu.ownerDocument, type: 'fullscreenchange', listener: schedule }, { target: menu, type: 'toggle', listener: closeOutsideOwner }, ...['resize', 'orientationchange', INTERFACE_SCALE_CHANGED_EVENT, PANE_RELAYOUT_EVENT].map((type) => ({ target: view, type, listener: schedule, options: { passive: true } })), ...(viewport ? ['resize', 'scroll'].map((type) => ({ target: viewport, type, listener: schedule, options: { passive: true } })) : [])]);
    return (): void => {
        release();
        if (frame !== null) view.cancelAnimationFrame(frame);
    };
};

export { hideCommandMenuPopover, observeCommandMenuViewport, positionCommandMenu, showCommandMenuPopover };
export type { CommandMenuPositionOptions };
