/* SoAI - Presence motion layout geometry [frontend/assets/ts/core/animations/presence/presenceGeometry.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

type PresenceAxis = 'inline' | 'block';
type PresenceSide = 'start' | 'end';
type PresenceGapSide = PresenceSide | null;
type PresenceKeyframe = Record<string, string | number>;

interface PresenceGeometry {
    axis: PresenceAxis;
    size: number;
    gap: number;
    gapSide: PresenceGapSide;
    collapseSide: PresenceSide;
}

interface PresenceAxisProperties {
    size: 'width' | 'height';
    minSize: 'minWidth' | 'minHeight';
    paddingStart: 'paddingInlineStart' | 'paddingBlockStart';
    paddingEnd: 'paddingInlineEnd' | 'paddingBlockEnd';
    borderStart: 'borderInlineStartWidth' | 'borderBlockStartWidth';
    borderEnd: 'borderInlineEndWidth' | 'borderBlockEndWidth';
    marginStart: 'marginInlineStart' | 'marginBlockStart';
    marginEnd: 'marginInlineEnd' | 'marginBlockEnd';
}

const INLINE_AXIS_PROPERTIES: PresenceAxisProperties = {
    size: 'width',
    minSize: 'minWidth',
    paddingStart: 'paddingInlineStart',
    paddingEnd: 'paddingInlineEnd',
    borderStart: 'borderInlineStartWidth',
    borderEnd: 'borderInlineEndWidth',
    marginStart: 'marginInlineStart',
    marginEnd: 'marginInlineEnd'
};

const BLOCK_AXIS_PROPERTIES: PresenceAxisProperties = {
    size: 'height',
    minSize: 'minHeight',
    paddingStart: 'paddingBlockStart',
    paddingEnd: 'paddingBlockEnd',
    borderStart: 'borderBlockStartWidth',
    borderEnd: 'borderBlockEndWidth',
    marginStart: 'marginBlockStart',
    marginEnd: 'marginBlockEnd'
};

const resolveAxisProperties = (axis: PresenceAxis): PresenceAxisProperties => (axis === 'inline' ? INLINE_AXIS_PROPERTIES : BLOCK_AXIS_PROPERTIES);

const readComputedStyle = (element: Element): CSSStyleDeclaration | null => element.ownerDocument.defaultView?.getComputedStyle(element) ?? null;

const parsePixels = (value: string): number => {
    const parsed = Number.parseFloat(value);
    return Number.isFinite(parsed) ? parsed : 0;
};

const isRendered = (element: Element): boolean => element.getClientRects().length > 0;
const resolveLayoutParent = (element: Element): Element | null => {
    let parent = element.parentElement;
    while (parent && readComputedStyle(parent)?.display === 'contents') {
        parent = parent.parentElement;
    }
    return parent;
};

const isLayoutParentRendered = (element: Element): boolean => {
    const parent = resolveLayoutParent(element);
    return parent !== null && isRendered(parent);
};

const hasRenderedItem = (items: readonly Element[]): boolean =>
    items.some((item) => {
        const style = readComputedStyle(item);
        if (style?.position === 'absolute' || style?.position === 'fixed') return false;
        if (style?.display === 'contents') {
            return hasRenderedItem(Array.from(item.children));
        }
        return isRendered(item);
    });

const collectSiblings = (element: Element, direction: 'previous' | 'next'): Element[] => {
    const siblings: Element[] = [];
    let node: Element | null = element;
    while (node) {
        let sibling = direction === 'next' ? node.nextElementSibling : node.previousElementSibling;
        while (sibling) {
            siblings.push(sibling);
            sibling = direction === 'next' ? sibling.nextElementSibling : sibling.previousElementSibling;
        }
        const parent: Element | null = node.parentElement;
        node = parent && readComputedStyle(parent)?.display === 'contents' ? parent : null;
    }
    return siblings;
};
const resolveGapSide = (element: Element): PresenceGapSide => {
    if (hasRenderedItem(collectSiblings(element, 'next'))) {
        return 'end';
    }
    if (hasRenderedItem(collectSiblings(element, 'previous'))) {
        return 'start';
    }
    return null;
};

const FLEX_END_JUSTIFIED = /(^|\s)flex-end$/;
const END_JUSTIFIED = /(^|\s)end$/;
const START_JUSTIFIED = /(^|\s)start$/;

const toLogicalSide = (side: PresenceSide, reversed: boolean): PresenceSide => (reversed ? (side === 'start' ? 'end' : 'start') : side);

const isPackedAtMainEnd = (justifyContent: string, reversed: boolean): boolean => FLEX_END_JUSTIFIED.test(justifyContent) || (reversed ? START_JUSTIFIED : END_JUSTIFIED).test(justifyContent);

const resolvePresenceAxis = (style: CSSStyleDeclaration, parentStyle: CSSStyleDeclaration | null): PresenceAxis | null => {
    if (style.position === 'absolute' || style.position === 'fixed') {
        return null;
    }
    if (!parentStyle) {
        return null;
    }
    if (parentStyle.display.includes('flex')) {
        return parentStyle.flexDirection.startsWith('column') ? 'block' : 'inline';
    }
    if (parentStyle.display.includes('grid')) {
        return null;
    }
    return style.display.startsWith('inline') ? 'inline' : 'block';
};
const measurePresenceGeometry = (element: HTMLElement): PresenceGeometry | null => {
    const style = readComputedStyle(element);
    if (!style) {
        return null;
    }
    const parent = resolveLayoutParent(element);
    const parentStyle = parent ? readComputedStyle(parent) : null;
    const axis = resolvePresenceAxis(style, parentStyle);
    if (!axis || !parentStyle) {
        return null;
    }
    const rawSize = style[resolveAxisProperties(axis).size];
    if (!rawSize.endsWith('px')) {
        return null;
    }
    const size = parsePixels(rawSize);
    const isFlex = parentStyle.display.includes('flex');
    const gap = isFlex ? parsePixels(axis === 'inline' ? parentStyle.columnGap : parentStyle.rowGap) : 0;
    const reversed = isFlex && parentStyle.flexDirection.endsWith('-reverse');
    const gapSide = gap > 0 ? resolveGapSide(element) : null;
    const collapseSide = (isFlex && isPackedAtMainEnd(parentStyle.justifyContent, reversed)) || gapSide === 'start' ? 'start' : 'end';
    return { axis, size, gap, gapSide: gapSide && toLogicalSide(gapSide, reversed), collapseSide: toLogicalSide(collapseSide, reversed) };
};

const capturePresenceLayoutFrame = (style: CSSStyleDeclaration, geometry: PresenceGeometry | null): PresenceKeyframe | null => {
    if (!geometry) return null;
    return Object.fromEntries(Object.values(resolveAxisProperties(geometry.axis)).map((property) => [property, style[property]]));
};

const buildPresenceLayoutKeyframes = (element: HTMLElement, geometry: PresenceGeometry | null): { collapsed: PresenceKeyframe; expanded: PresenceKeyframe } => {
    if (!geometry) return { collapsed: {}, expanded: {} };
    const properties = resolveAxisProperties(geometry.axis);
    const expanded = { flexShrink: 0, [properties.size]: `${geometry.size}px` };
    if (element.hasAttribute('data-presence-collapse-size')) return { collapsed: { ...expanded, [properties.size]: '0px' }, expanded };
    const style = readComputedStyle(element);
    if (!style) return { collapsed: {}, expanded: {} };
    if (geometry.axis === 'block' && style.getPropertyValue('--presence-collapse-block').trim() === '1') {
        const frame = { ...expanded, minHeight: '0px', overflow: 'clip' };
        const collapsed = {
            ...frame,
            height: '0px',
            paddingBlock: '0px',
            borderBlockWidth: '0px',
            marginBlockStart: geometry.gapSide === 'start' ? `${-geometry.gap}px` : '0px',
            marginBlockEnd: geometry.gapSide === 'end' ? `${-geometry.gap}px` : '0px'
        };
        return { collapsed, expanded: frame };
    }
    const marginStart = parsePixels(style[properties.marginStart]);
    const marginEnd = parsePixels(style[properties.marginEnd]);
    const padding = parsePixels(style[properties.paddingStart]) + parsePixels(style[properties.paddingEnd]);
    const border = parsePixels(style[properties.borderStart]) + parsePixels(style[properties.borderEnd]);
    const outerSize = geometry.size + (style.boxSizing === 'border-box' ? 0 : padding + border);
    const gap = geometry.gapSide ? geometry.gap : 0;
    const margin = geometry.collapseSide === 'start' ? properties.marginStart : properties.marginEnd;
    const otherMargin = geometry.collapseSide === 'start' ? marginEnd : marginStart;
    return { collapsed: { ...expanded, [margin]: `${-outerSize - otherMargin - gap}px` }, expanded };
};

export { buildPresenceLayoutKeyframes, capturePresenceLayoutFrame, isLayoutParentRendered, isRendered, measurePresenceGeometry, parsePixels, readComputedStyle };
export type { PresenceKeyframe };
