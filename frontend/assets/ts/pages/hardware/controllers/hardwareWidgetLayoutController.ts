/* SoAI - Hardware page widget density and motion [frontend/assets/ts/pages/hardware/controllers/hardwareWidgetLayoutController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { cancelReorderMotion, captureReorderMotion } from '@core/animations/reorderMotion.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { ElementResizeRedrawWatcher } from '@core/layout/elementResizeRedraw.ts';
import { requireClosestElement } from '@core/dom/attributes.ts';
import { dom } from '@core/dom/dom.ts';
import { createViewModeValidator, persistViewMode, readStoredViewMode } from '@core/uiprimitives/viewmode/public.ts';

const WIDGET_SECTION_SELECTOR = '.hardware-widgets-section';
const STORAGE_KEY = 'soai.hardware.widgetLayout';
const validateMode = createViewModeValidator(['cards', 'icons']);

const resizeWatchers = new WeakMap<HTMLElement, ElementResizeRedrawWatcher>();

const sizeHardwareWidgets = (container: HTMLElement): void => {
    const widget = dom.resolve('.hardware-widget', container);
    if (!(widget instanceof HTMLElement)) return;
    const width = Number.parseFloat(getComputedStyleStrict(widget).getPropertyValue('--layout-hardware-widget-width'));
    const style = getComputedStyleStrict(container);
    const padding = Number.parseFloat(style.paddingTop) + Number.parseFloat(style.paddingBottom);
    const section = requireClosestElement(container, WIDGET_SECTION_SELECTOR, 'Hardware widget layout');
    const header = dom.resolve('.section-header', section);
    if (!(header instanceof HTMLElement)) throw new Error('Hardware widget section is missing');
    const sectionStyle = getComputedStyleStrict(section);
    const border = Number.parseFloat(sectionStyle.borderTopWidth) + Number.parseFloat(sectionStyle.borderBottomWidth);
    dom.setStyle(section, 'min-height', `${width + padding + header.offsetHeight + border}px`);
    const available = container.clientHeight - padding;
    const gap = Number.parseFloat(style.columnGap);
    if (!resizeWatchers.has(container)) {
        const watcher = new ElementResizeRedrawWatcher();
        watcher.observe(container, () => sizeHardwareWidgets(container));
        resizeWatchers.set(container, watcher);
    }
    if (available <= gap) return;
    dom.setStyle(container, '--hardware-widget-layout-large-scale', String(available / width));
    dom.setStyle(container, '--hardware-widget-layout-compact-scale', String((available - gap) / (2 * width)));
};

const destroyHardwareWidgetLayout = (container: HTMLElement): void => {
    cancelReorderMotion(container);
    resizeWatchers.get(container)?.disconnect();
    resizeWatchers.delete(container);
};

const applyLayout = (container: HTMLElement, compact: boolean): void => {
    sizeHardwareWidgets(container);
    container.dataset['widgetLayout'] = compact ? 'compact' : 'large';
    const button = dom.resolve('#hardwareWidgetLayoutToggle', requireClosestElement(container, WIDGET_SECTION_SELECTOR, 'Hardware widget layout'));
    if (!(button instanceof HTMLButtonElement)) throw new Error('Hardware widget layout button is missing');
    button.setAttribute('aria-pressed', String(compact));
};

const updateHardwareWidgetLayout = (container: HTMLElement, count: number): void => {
    if (!container.isConnected) return;
    const stored = readStoredViewMode(STORAGE_KEY, validateMode);
    applyLayout(container, stored === null ? count > 4 : stored === 'icons');
};

const toggleHardwareWidgetLayout = (button: HTMLElement): void => {
    const container = dom.resolve('#hardwareWidgetsContainer', requireClosestElement(button, WIDGET_SECTION_SELECTOR, 'Hardware widget layout'));
    if (!(container instanceof HTMLElement)) throw new Error('Hardware widget layout container is missing');
    const compact = container.dataset['widgetLayout'] !== 'compact';
    persistViewMode(STORAGE_KEY, compact ? 'icons' : 'cards');
    const motion = captureReorderMotion(container, null, [], '.hardware-widget', true);
    applyLayout(container, compact);
    motion.play();
};

export { destroyHardwareWidgetLayout, toggleHardwareWidgetLayout, updateHardwareWidgetLayout };
