/* SoAI - Centralized viewport and layout geometry measurement [frontend/assets/ts/core/layout/elementGeometry.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { parsePositiveCssPixelValue } from '@core/dom/attributes.ts';
import { isDocument } from '@core/dom/domEnvironment.ts';
import { getComputedStyleStrict, getDocumentElement } from '@core/environment/public.ts';
import { isRtl } from '@core/layout/direction.ts';
import { interfaceScaleFactorFromRoot, resolveInterfaceScalePercentFromRoot } from '@core/layout/interfaceScale.ts';

interface GeometryBox {
    x: number;
    y: number;
    left: number;
    top: number;
    right: number;
    bottom: number;
    width: number;
    height: number;
}

interface GeometryPoint {
    x: number;
    y: number;
}

interface GeometryDimensions {
    width: number;
    height: number;
}

type GeometryMeasurable = Element | Range;
type PointerGeometryEvent = MouseEvent | PointerEvent;
const resolveMeasurementDocument = (measurable: GeometryMeasurable): Document => {
    const ancestor = 'commonAncestorContainer' in measurable ? measurable.commonAncestorContainer : measurable;
    const documentRef = isDocument(ancestor) ? ancestor : ancestor.ownerDocument;
    if (!documentRef) {
        throw new Error('Geometry measurement requires an owning document');
    }
    return documentRef;
};

const resolveScopeDocument = (scope: Document | Element): Document => (isDocument(scope) ? scope : scope.ownerDocument);

const toLayoutPixels = (viewportPixels: number, scope: Document | Element = getDocumentElement()): number => {
    const root = resolveScopeDocument(scope).documentElement;
    return viewportPixels / interfaceScaleFactorFromRoot(root);
};

const measureLayoutViewport = (scope: Document | Element = getDocumentElement()): GeometryDimensions => {
    const documentRef = resolveScopeDocument(scope);
    const view = documentRef.defaultView;
    if (!view) {
        throw new Error('Layout viewport measurement requires an owning window');
    }
    const scale = interfaceScaleFactorFromRoot(documentRef.documentElement);
    return {
        width: view.innerWidth / scale,
        height: view.innerHeight / scale
    };
};

const measureLayoutContentDimensions = (element: Element, { viewportCoordinates = false }: { viewportCoordinates?: boolean } = {}): GeometryDimensions => {
    const box = viewportCoordinates ? measureViewportBox(element) : measureLayoutBox(element);
    const styles = getComputedStyleStrict(element);
    return {
        width: box.width - parsePositiveCssPixelValue(styles.borderInlineStartWidth, 0) - parsePositiveCssPixelValue(styles.borderInlineEndWidth, 0) - parsePositiveCssPixelValue(styles.paddingInlineStart, 0) - parsePositiveCssPixelValue(styles.paddingInlineEnd, 0),
        height: box.height - parsePositiveCssPixelValue(styles.borderBlockStartWidth, 0) - parsePositiveCssPixelValue(styles.borderBlockEndWidth, 0) - parsePositiveCssPixelValue(styles.paddingBlockStart, 0) - parsePositiveCssPixelValue(styles.paddingBlockEnd, 0)
    };
};

const resolveUiViewportElement = (scope: Element): Element | null => {
    for (let ancestor: Element | null = scope; ancestor !== null; ancestor = ancestor.parentElement) {
        if (ancestor === scope.ownerDocument.fullscreenElement || getComputedStyleStrict(ancestor).containerName.split(/\s+/).includes('ui-viewport')) return ancestor;
    }
    return null;
};

const measureUiViewport = (scope: Element): GeometryDimensions => {
    const viewport = resolveUiViewportElement(scope);
    return viewport ? measureLayoutContentDimensions(viewport, { viewportCoordinates: scope.ownerDocument.fullscreenElement?.contains(viewport) === true }) : measureLayoutViewport(scope);
};

const measureUiViewportBox = (scope: Element): GeometryBox => {
    const viewport = resolveUiViewportElement(scope);
    const dimensions = measureUiViewport(scope);
    const styles = viewport ? getComputedStyleStrict(viewport) : null;
    const box = viewport ? (scope.ownerDocument.fullscreenElement?.contains(viewport) ? measureViewportBox(viewport) : measureLayoutBox(viewport)) : null;
    const left = (box?.left ?? 0) + (styles ? parsePositiveCssPixelValue(styles.borderLeftWidth, 0) + parsePositiveCssPixelValue(styles.paddingLeft, 0) : 0);
    const top = (box?.top ?? 0) + (styles ? parsePositiveCssPixelValue(styles.borderTopWidth, 0) + parsePositiveCssPixelValue(styles.paddingTop, 0) : 0);
    return { x: left, y: top, left, top, right: left + dimensions.width, bottom: top + dimensions.height, ...dimensions };
};

const measureVisualViewportBlockEnd = (scope: Document | Element = getDocumentElement()): number | null => {
    const viewport = resolveScopeDocument(scope).defaultView?.visualViewport;
    return viewport ? toLayoutPixels(viewport.offsetTop + viewport.height, scope) : null;
};

const measureVisualViewportBox = (scope: Element): GeometryBox => {
    const documentRef = scope.ownerDocument;
    const view = documentRef.defaultView;
    if (!view) throw new Error('Visual viewport measurement requires an owning window');
    const viewport = view.visualViewport;
    const scale = documentRef.fullscreenElement?.contains(scope) ? 1 : interfaceScaleFactorFromRoot(documentRef.documentElement);
    const left = (viewport?.offsetLeft ?? 0) / scale;
    const top = (viewport?.offsetTop ?? 0) / scale;
    const width = (viewport?.width ?? view.innerWidth) / scale;
    const height = (viewport?.height ?? view.innerHeight) / scale;
    return { x: left, y: top, left, top, right: left + width, bottom: top + height, width, height };
};

const measureElementLayoutDimensions = (element: HTMLElement): GeometryDimensions => ({
    width: element.clientWidth,
    height: element.clientHeight
});

const measureElementBorderBoxDimensions = (element: HTMLElement, style = getComputedStyleStrict(element)): GeometryDimensions => {
    const width = Number.parseFloat(style.width);
    const height = Number.parseFloat(style.height);
    const borderBox = style.boxSizing === 'border-box';
    return {
        width: Number.isFinite(width) ? width + (borderBox ? 0 : parsePositiveCssPixelValue(style.paddingLeft, 0) + parsePositiveCssPixelValue(style.paddingRight, 0) + parsePositiveCssPixelValue(style.borderLeftWidth, 0) + parsePositiveCssPixelValue(style.borderRightWidth, 0)) : element.offsetWidth,
        height: Number.isFinite(height) ? height + (borderBox ? 0 : parsePositiveCssPixelValue(style.paddingTop, 0) + parsePositiveCssPixelValue(style.paddingBottom, 0) + parsePositiveCssPixelValue(style.borderTopWidth, 0) + parsePositiveCssPixelValue(style.borderBottomWidth, 0)) : element.offsetHeight
    };
};

const createGeometryBox = (rectangle: DOMRect | DOMRectReadOnly, divisor: number): GeometryBox => ({
    x: rectangle.x / divisor,
    y: rectangle.y / divisor,
    left: rectangle.left / divisor,
    top: rectangle.top / divisor,
    right: rectangle.right / divisor,
    bottom: rectangle.bottom / divisor,
    width: rectangle.width / divisor,
    height: rectangle.height / divisor
});

const DEVICE_PIXEL_EPSILON = 0.001;

const greatestCommonDivisor = (left: number, right: number): number => (right === 0 ? left : greatestCommonDivisor(right, left % right));

const measureScaledPixelGrid = (scope: Document | Element = getDocumentElement()): number => {
    const documentRef = resolveScopeDocument(scope);
    const devicePixelRatio = documentRef.defaultView?.devicePixelRatio ?? 1;
    const percent = resolveInterfaceScalePercentFromRoot(documentRef.documentElement);
    return 100 / greatestCommonDivisor(percent, 100) / devicePixelRatio;
};

const roundToScaledDevicePixels = (documentRef: Document, cssPixels: number): number => {
    const grid = measureScaledPixelGrid(documentRef);
    return Math.max(0, Math.ceil(cssPixels / grid - DEVICE_PIXEL_EPSILON)) * grid;
};

const measureInlineScrollbarGutter = (entry: ResizeObserverEntry): number | null => {
    const borderBox = entry.borderBoxSize[0];
    const contentBox = entry.contentBoxSize[0];
    if (!borderBox || !contentBox) return null;
    const style = getComputedStyleStrict(entry.target);
    const padding = parsePositiveCssPixelValue(style.paddingInlineStart, 0) + parsePositiveCssPixelValue(style.paddingInlineEnd, 0);
    const border = parsePositiveCssPixelValue(style.borderInlineStartWidth, 0) + parsePositiveCssPixelValue(style.borderInlineEndWidth, 0);
    const edges = style.scrollbarGutter.includes('both-edges') ? 2 : 1;
    const view = entry.target.ownerDocument.defaultView;
    if (!view) return null;
    const scale = interfaceScaleFactorFromRoot(entry.target.ownerDocument.documentElement) * view.devicePixelRatio;
    const gutter = Math.max(0, (borderBox.inlineSize - contentBox.inlineSize - padding - border) / edges);
    return Math.round(gutter * scale) / scale;
};

interface ScrollbarMetrics {
    inlineSize: number;
    type: 'hidden' | 'overlay' | 'gutter';
}

const SCROLLBAR_PROBE_CLASS = 'ui-scrollbar-probe';

const measureScrollbarMetrics = (scope: Document | Element = getDocumentElement()): ScrollbarMetrics => {
    const documentRef = resolveScopeDocument(scope);
    const probe = documentRef.createElement('div');
    probe.className = SCROLLBAR_PROBE_CLASS;
    documentRef.body.append(probe);
    try {
        const inlineSize = roundToScaledDevicePixels(documentRef, Math.max(0, probe.offsetWidth - probe.clientWidth));
        const hidden = getComputedStyleStrict(probe).scrollbarWidth === 'none';
        return { inlineSize, type: hidden ? 'hidden' : inlineSize === 0 ? 'overlay' : 'gutter' };
    } finally {
        probe.remove();
    }
};

const SCROLLBAR_OVERLAY_INLINE_SIZE_PROPERTY = '--ui-scrollbar-overlay-inline-size';

const isScrollbarPointerPress = (event: PointerEvent): boolean => {
    const target = event.target;
    if (!(target instanceof HTMLElement)) return false;
    const scrollsBlock = target.scrollHeight > target.clientHeight;
    const scrollsInline = target.scrollWidth > target.clientWidth;
    if (!scrollsBlock && !scrollsInline) return false;
    const box = measureLayoutBox(target);
    const point = measureLayoutPoint(event, target);
    const inline = point.x - box.left - target.clientLeft;
    const block = point.y - box.top - target.clientTop;
    if (inline < 0 || block < 0 || inline >= target.clientWidth || block >= target.clientHeight) return true;
    const overlay = parsePositiveCssPixelValue(getComputedStyleStrict(target).getPropertyValue(SCROLLBAR_OVERLAY_INLINE_SIZE_PROPERTY), 0);
    const fromInlineEnd = isRtl(target) ? inline : target.clientWidth - inline;
    return overlay > 0 && ((scrollsBlock && fromInlineEnd <= overlay) || (scrollsInline && target.clientHeight - block <= overlay));
};

const measureViewportBox = (measurable: GeometryMeasurable): GeometryBox => createGeometryBox(measurable.getBoundingClientRect(), 1);

const measureLayoutBox = (measurable: GeometryMeasurable, { uiViewportCoordinates = false }: { uiViewportCoordinates?: boolean } = {}): GeometryBox => {
    const documentRef = resolveMeasurementDocument(measurable);
    const ancestor = 'commonAncestorContainer' in measurable ? measurable.commonAncestorContainer : measurable;
    if (uiViewportCoordinates && documentRef.fullscreenElement?.contains(ancestor)) return measureViewportBox(measurable);
    const root = documentRef.documentElement;
    return createGeometryBox(measurable.getBoundingClientRect(), interfaceScaleFactorFromRoot(root));
};

const TRANSFORM_MATRIX_PATTERN = /^matrix\(([^)]+)\)$/;

const measureUntransformedLayoutBox = (element: Element, options: { uiViewportCoordinates?: boolean } = {}): GeometryBox => {
    const box = measureLayoutBox(element, options);
    const style = getComputedStyleStrict(element);
    const [scaleX = 1, skewY = 0, skewX = 0, scaleY = 1, translateX = 0, translateY = 0] = TRANSFORM_MATRIX_PATTERN.exec(style.transform)?.[1]?.split(',').map(Number.parseFloat) ?? [];
    if (skewY !== 0 || skewX !== 0 || scaleX === 0 || scaleY === 0) return box;
    const [originX = '0', originY = '0'] = style.transformOrigin.split(' ');
    const width = box.width / scaleX;
    const height = box.height / scaleY;
    const left = box.left - Number.parseFloat(originX) * (1 - scaleX) - translateX;
    const top = box.top - Number.parseFloat(originY) * (1 - scaleY) - translateY;
    return { x: left, y: top, left, top, right: left + width, bottom: top + height, width, height };
};

const measureLayoutRectangles = (measurable: GeometryMeasurable): GeometryBox[] => {
    const root = resolveMeasurementDocument(measurable).documentElement;
    const scale = interfaceScaleFactorFromRoot(root);
    return Array.from(measurable.getClientRects(), (rectangle) => createGeometryBox(rectangle, scale));
};

const GRID_LINE_NAMES_PATTERN = /\[[^\]]*\]/g;
const RESOLVED_GRID_TRACK_PATTERN = /^\d+(?:\.\d+)?px$/;

const measureGridColumnTracks = (element: Element): number[] | null => {
    if (!element.isConnected) return null;
    const tracks = getComputedStyleStrict(element).gridTemplateColumns.replace(GRID_LINE_NAMES_PATTERN, ' ').trim().split(/\s+/);
    return tracks.length > 0 && tracks.every((track) => RESOLVED_GRID_TRACK_PATTERN.test(track)) ? tracks.map((track) => Number.parseFloat(track)) : null;
};

const measureGridColumnCount = (element: Element): number | null => measureGridColumnTracks(element)?.length ?? null;

const measurePaintedTranslate = (element: Element): GeometryPoint => {
    const [horizontal = '0', vertical = '0'] = getComputedStyleStrict(element).translate.split(' ');
    return { x: Number.parseFloat(horizontal) || 0, y: Number.parseFloat(vertical) || 0 };
};

const measureViewportPoint = (event: PointerGeometryEvent): GeometryPoint => ({ x: event.clientX, y: event.clientY });

const measureLayoutPoint = (event: PointerGeometryEvent, scope: Document | Element = getDocumentElement()): GeometryPoint => ({
    x: toLayoutPixels(event.clientX, scope),
    y: toLayoutPixels(event.clientY, scope)
});

const measureViewportTouchPoint = (touch: Touch): GeometryPoint => ({ x: touch.clientX, y: touch.clientY });

const measureLayoutTouchPoint = (touch: Touch, scope: Document | Element = getDocumentElement()): GeometryPoint => ({
    x: toLayoutPixels(touch.clientX, scope),
    y: toLayoutPixels(touch.clientY, scope)
});

export { isScrollbarPointerPress, measureElementBorderBoxDimensions, measureLayoutContentDimensions, measureUiViewport, measureUiViewportBox, resolveUiViewportElement, measureElementLayoutDimensions, measureGridColumnCount, measureGridColumnTracks, measureLayoutBox, measureUntransformedLayoutBox, measureLayoutPoint, measureLayoutRectangles, measureLayoutTouchPoint, measureLayoutViewport, measurePaintedTranslate, measureVisualViewportBlockEnd, measureVisualViewportBox, measureScrollbarMetrics, measureInlineScrollbarGutter, measureViewportBox, measureViewportPoint, measureViewportTouchPoint, toLayoutPixels, measureScaledPixelGrid };
export type { GeometryBox, GeometryDimensions, GeometryMeasurable, GeometryPoint, PointerGeometryEvent };
