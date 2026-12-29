/* SoAI - Charts feature state effects [frontend/assets/ts/features/charts/component/state/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isFunction } from '@core/typeGuards.ts';
import type { ColorPalette } from '@features/charts/chartTypes.ts';
import { isTransparentColor } from '@features/charts/component/chartComponentStatics.ts';
import { getStyleSources, readCssVariable } from '@features/charts/component/state/adapters.ts';

const resolveCanvasBaseBackground = (element: HTMLElement, colors: ColorPalette): string => {
    const doc = element.ownerDocument;
    const win = doc.defaultView;
    if (!win || !isFunction(win.getComputedStyle)) {
        throw new Error('Chart requires window.getComputedStyle');
    }
    const styles = getStyleSources(element);
    const explicitCanvasBackground = readCssVariable(styles, '--chart-canvas-base-background');
    if (explicitCanvasBackground) {
        return isTransparentColor(explicitCanvasBackground) ? '' : explicitCanvasBackground;
    }
    const cssBackground = readCssVariable(styles, ['--surface-chart', '--surface-card', '--bg-primary', '--glass-surface-strong', '--bg-secondary']);
    if (cssBackground && !isTransparentColor(cssBackground)) {
        return cssBackground;
    }

    let node: HTMLElement | null = element;
    for (let depth = 0; depth < 6 && node; depth += 1, node = node.parentElement) {
        const nodeStyles = win.getComputedStyle(node);
        const nodeBackground = nodeStyles.backgroundColor || nodeStyles.background;
        if (nodeBackground && !isTransparentColor(nodeBackground)) return nodeBackground;
    }

    const documentElement = doc.documentElement;
    const documentBackground = win.getComputedStyle(documentElement).backgroundColor;
    if (documentBackground && !isTransparentColor(documentBackground)) return documentBackground;

    const bodyBackground = win.getComputedStyle(doc.body).backgroundColor;
    if (bodyBackground && !isTransparentColor(bodyBackground)) return bodyBackground;

    return colors.background ?? '';
};

export { resolveCanvasBaseBackground };
