/* SoAI - Shared routing runtime bindings [frontend/assets/ts/core/routing/pages/movablesections/runtimeBindings.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { scheduleRequiredRender } from '@core/runtime/animationFrames.ts';
import { PANE_RELAYOUT_EVENT } from '@core/layout/paneRelayout.ts';
import { resolveMovableSectionElements } from '@core/routing/pages/movablesections/grid.ts';
import type { MovableSectionId, MovableSectionLayoutContext } from '@core/routing/pages/movablesections/types.ts';
import { AutoScroller } from '@core/ui/AutoScroller.ts';
import { GridAnimator } from '@core/ui/GridAnimator.ts';

interface MovableSectionRuntimeBindingTarget<TSectionId extends MovableSectionId> extends MovableSectionLayoutContext<TSectionId> {
    responsiveDisposers: Array<() => void>;
    initializeResponsiveLayout: () => void;
    toggleGridMode: (collapsed: boolean) => void;
    updateResponsiveLayout: () => void;
    cancelDrag: () => void;
}

const resetMovableSectionRuntimeBindings = <TSectionId extends MovableSectionId>(target: MovableSectionRuntimeBindingTarget<TSectionId>): void => {
    target.longPressCancel?.();
    target.cancelDrag();
    disposeMovableSectionBindings(target);
    for (const dispose of target.responsiveDisposers) {
        dispose();
    }
    target.responsiveDisposers = [];
    target.gridAnimator?.destroy();
    target.gridAnimator = null;
    target.autoScroller?.destroy();
    target.autoScroller = null;
    target.gridElement = null;
    target.metrics = null;
};

const disposeMovableSectionBindings = <TSectionId extends MovableSectionId>(target: MovableSectionRuntimeBindingTarget<TSectionId>): void => {
    for (const dispose of target.sectionDisposers) {
        try {
            dispose();
        } catch (error) {
            const runtimeError = ensureError(error);
            target.host.logger('debug', target.config.logLabel, { name: runtimeError.name, message: runtimeError.message });
        }
    }
    target.sectionDisposers = [];
};

const initializeMovableSectionRuntimeBindings = <TSectionId extends MovableSectionId>(target: MovableSectionRuntimeBindingTarget<TSectionId>): void => {
    resetMovableSectionRuntimeBindings(target);
    target.gridElement = target.host.requireHTMLElement(target.config.gridSelector);
    target.initializeResponsiveLayout();
    const windowRef = target.gridElement.ownerDocument.defaultView;
    if (!windowRef) throw new Error('Movable grid requires a document window');
    const responsiveHandler = (): void => target.updateResponsiveLayout();
    target.responsiveDisposers.push(target.host.on(windowRef, 'resize', responsiveHandler));
    target.responsiveDisposers.push(target.host.on(windowRef, INTERFACE_SCALE_CHANGED_EVENT, responsiveHandler));
    target.responsiveDisposers.push(target.host.on(windowRef, PANE_RELAYOUT_EVENT, responsiveHandler));
    let observedWidth = target.gridElement.clientWidth;
    let cancelWidthFrame: (() => void) | null = null;
    const widthObserver = new windowRef.ResizeObserver((): void => {
        const width = target.gridElement?.clientWidth ?? observedWidth;
        if (width === observedWidth) return;
        observedWidth = width;
        if (cancelWidthFrame !== null) return;
        cancelWidthFrame = scheduleRequiredRender(() => {
            cancelWidthFrame = null;
            responsiveHandler();
        });
    });
    widthObserver.observe(target.gridElement);
    target.responsiveDisposers.push(() => {
        widthObserver.disconnect();
        cancelWidthFrame?.();
        cancelWidthFrame = null;
    });
    target.gridAnimator = new GridAnimator({
        gridElement: target.gridElement,
        getSections: (container: HTMLElement): HTMLElement[] => resolveMovableSectionElements(container, target.config.sectionSelector).filter((section: HTMLElement): boolean => !section.hidden),
        getSectionId: (section: HTMLElement): string | null => resolveMovableSectionElementId(target, section)
    });
    target.autoScroller = new AutoScroller({ scrollContainer: target.host.optionalUI('.page-scrollable') });
};

const resolveMovableSectionElementId = <TSectionId extends MovableSectionId>(target: MovableSectionRuntimeBindingTarget<TSectionId>, section: HTMLElement): string | null => {
    const sectionId = section.getAttribute(target.config.sectionIdAttribute);
    return sectionId && target.config.isSectionId(sectionId) ? sectionId : null;
};

export { disposeMovableSectionBindings, initializeMovableSectionRuntimeBindings, resetMovableSectionRuntimeBindings };
export type { MovableSectionRuntimeBindingTarget };
