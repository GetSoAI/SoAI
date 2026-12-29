/* SoAI - Chat feature advanced scroll preview styles [frontend/assets/ts/features/chat/chatuimanager/advancedScrollPreviewStyles.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CSS_CLASSES } from '@core/cssConstants.ts';
import { syncStyleProperty } from '@core/dom/patching.ts';
import type { LayoutMetrics, ThumbRect } from '@features/chat/chatuimanager/advancedScrollPreviewLayout.ts';
import type { ChatUIManagerContext } from '@features/chat/chatuimanager/types.ts';

interface AdvancedScrollPreviewStyleElements {
    overlay: HTMLElement;
    viewport: HTMLElement;
    fadeTop: HTMLElement;
    fadeBottom: HTMLElement;
}

const resetAdvancedScrollPreviewStyles = (context: ChatUIManagerContext, elements: AdvancedScrollPreviewStyleElements): void => {
    context.dependencies.toggleClassName(elements.overlay, CSS_CLASSES.HOVER, false);
    syncStyleProperty(elements.viewport, 'top', '');
    syncStyleProperty(elements.viewport, 'height', '');
    syncStyleProperty(elements.fadeTop, 'height', '');
    syncStyleProperty(elements.fadeBottom, 'height', '');
};

const applyAdvancedScrollPreviewThumbStyles = (elements: Omit<AdvancedScrollPreviewStyleElements, 'overlay'>, layout: LayoutMetrics, thumb: ThumbRect): void => {
    syncStyleProperty(elements.viewport, 'top', `${thumb.thumbTop}px`);
    syncStyleProperty(elements.viewport, 'height', `${thumb.thumbHeight}px`);
    syncStyleProperty(elements.fadeTop, 'height', `${Math.max(0, thumb.thumbTop)}px`);
    syncStyleProperty(elements.fadeBottom, 'height', `${Math.max(0, layout.grooveHeight - thumb.thumbTop - thumb.thumbHeight)}px`);
};

export { applyAdvancedScrollPreviewThumbStyles, resetAdvancedScrollPreviewStyles };
