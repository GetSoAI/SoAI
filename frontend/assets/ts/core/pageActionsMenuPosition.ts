/* SoAI - Shared frontend page actions menu position [frontend/assets/ts/core/pageActionsMenuPosition.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isRtl } from '@core/layout/direction.ts';
import { measureLayoutBox, measureUiViewportBox, measureUntransformedLayoutBox, measureVisualViewportBox, type GeometryBox } from '@core/layout/elementGeometry.ts';
import { dom } from '@core/dom/dom.ts';
import { isHTMLElement } from '@core/typeGuards.ts';

const MENU_VIEWPORT_GAP_PX = 8;

const clearPageActionsMenuPosition = (menu: HTMLElement): void => {
    dom.setStyle(menu, '--page-actions-menu-left', null);
    dom.setStyle(menu, '--page-actions-menu-inset-inline-start', null);
    dom.setStyle(menu, '--page-actions-menu-width', null);
    dom.setStyle(menu, '--page-actions-menu-top', null);
    dom.setStyle(menu, '--page-actions-menu-min-width', null);
    dom.setStyle(menu, '--page-actions-menu-max-width', null);
    dom.setStyle(menu, '--page-actions-menu-max-height', null);
};

const measurePageActionsMenuBounds = (trigger: HTMLElement): GeometryBox => {
    const pane = measureUiViewportBox(trigger);
    const viewport = measureVisualViewportBox(trigger);
    const left = Math.max(pane.left, viewport.left);
    const top = Math.max(pane.top, viewport.top);
    const right = Math.min(pane.right, viewport.right);
    const bottom = Math.min(pane.bottom, viewport.bottom);
    return { x: left, y: top, left, top, right, bottom, width: Math.max(0, right - left), height: Math.max(0, bottom - top) };
};

interface MenuPlacement {
    originX: number;
    anchorY: number;
    opensAbove: boolean;
}

const syncPageActionsMenuPosition = (menu: HTMLElement, trigger: HTMLElement, options: { placement?: 'above' | 'below'; alignment?: 'start'; bounds?: GeometryBox; constrainHeight?: boolean } = {}): MenuPlacement => {
    const bounds = options.bounds ?? measureUiViewportBox(trigger);
    const viewportWidth = bounds.width;
    const maxWidth = Math.max(0, viewportWidth - MENU_VIEWPORT_GAP_PX * 2);
    dom.setStyle(menu, '--page-actions-menu-max-width', `${String(maxWidth)}px`);
    const triggerRect = measureUntransformedLayoutBox(trigger, { uiViewportCoordinates: true });
    dom.setStyle(menu, '--page-actions-menu-min-width', `${String(Math.min(triggerRect.width, maxWidth))}px`);
    dom.flush();
    let constrainedAbove = false;
    if (options.constrainHeight === true) {
        const below = Math.max(0, bounds.bottom - Math.max(bounds.top, triggerRect.bottom) - MENU_VIEWPORT_GAP_PX * 2);
        const above = Math.max(0, Math.min(bounds.bottom, triggerRect.top) - bounds.top - MENU_VIEWPORT_GAP_PX * 2);
        const contentHeight = menu.scrollHeight + menu.offsetHeight - menu.clientHeight;
        constrainedAbove = options.placement === 'above' || (options.placement === undefined && contentHeight > below && above > below);
        dom.setStyle(menu, '--page-actions-menu-max-height', `${String(constrainedAbove ? above : below)}px`);
        dom.flush();
    }
    const menuWidth = Math.min(menu.offsetWidth, maxWidth);
    const menuHeight = menu.offsetHeight;
    const alignLeft = options.alignment === 'start' ? !isRtl(trigger) : isRtl(trigger);
    const preferredLeft = alignLeft ? triggerRect.left : triggerRect.right - menuWidth;
    const maxLeft = Math.max(bounds.left + MENU_VIEWPORT_GAP_PX, bounds.right - menuWidth - MENU_VIEWPORT_GAP_PX);
    const left = Math.min(Math.max(bounds.left + MENU_VIEWPORT_GAP_PX, preferredLeft), maxLeft);
    const belowTop = triggerRect.bottom + MENU_VIEWPORT_GAP_PX;
    const aboveTop = triggerRect.top - menuHeight - MENU_VIEWPORT_GAP_PX;
    const shouldOpenAbove = options.constrainHeight === true ? constrainedAbove : options.placement === 'above' || (options.placement === undefined && belowTop + menuHeight > bounds.bottom - MENU_VIEWPORT_GAP_PX && aboveTop >= bounds.top + MENU_VIEWPORT_GAP_PX);
    const preferredTop = shouldOpenAbove ? aboveTop : belowTop;
    const maxTop = Math.max(bounds.top + MENU_VIEWPORT_GAP_PX, bounds.bottom - menuHeight - MENU_VIEWPORT_GAP_PX);
    const top = Math.min(Math.max(bounds.top + MENU_VIEWPORT_GAP_PX, preferredTop), maxTop);
    const containingBlockRect = isHTMLElement(menu.offsetParent) ? measureLayoutBox(menu.offsetParent, { uiViewportCoordinates: true }) : null;
    const adjustedLeft = containingBlockRect ? left - containingBlockRect.left : left;
    const adjustedTop = containingBlockRect ? top - containingBlockRect.top : top;
    const inlineStart = isRtl(menu) ? (containingBlockRect?.width ?? measureUiViewportBox(menu.ownerDocument.body).width) - adjustedLeft - menuWidth : adjustedLeft;
    dom.setStyle(menu, '--page-actions-menu-left', `${String(adjustedLeft)}px`);
    dom.setStyle(menu, '--page-actions-menu-inset-inline-start', `${String(inlineStart)}px`);
    dom.setStyle(menu, '--page-actions-menu-width', `${String(menuWidth)}px`);
    dom.setStyle(menu, '--page-actions-menu-top', `${String(adjustedTop)}px`);
    return {
        originX: Math.min(menuWidth, Math.max(0, triggerRect.left + triggerRect.width / 2 - left)),
        anchorY: adjustedTop + (shouldOpenAbove ? menuHeight : 0),
        opensAbove: shouldOpenAbove
    };
};

export { MENU_VIEWPORT_GAP_PX, clearPageActionsMenuPosition, measurePageActionsMenuBounds, syncPageActionsMenuPosition };
