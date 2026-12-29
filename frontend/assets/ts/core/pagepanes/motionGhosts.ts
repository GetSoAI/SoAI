/* SoAI - Static replicas of pane items that cross-fade the previous layout into the next one [frontend/assets/ts/core/pagepanes/motionGhosts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { stagePagePaneCrossfade } from '@core/pagepanes/motionAnimations.ts';
import { captureScrollState, dom } from '@core/dom/dom.ts';
import { captureMutableStyleDeclarations, createDynamicStyleScope } from '@core/dom/dynamicStyles.ts';
import { setSelectSelectedIndexAndSyncDefault, syncSelectDefaultSelectedToCurrent } from '@core/dom/selectSelection.ts';
import { getCspNonce } from '@core/security/cspNonce.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { measureLayoutBox, measureUiViewport, type GeometryBox } from '@core/layout/elementGeometry.ts';
import { isPagePaneItemMorphable, resolvePagePaneItemScale, selectPagePaneGhostItems, shouldCrossfadePagePaneItem, measurePagePaneItemOrigin, resolvePagePaneSection, type PagePaneItemPositions } from '@core/pagepanes/motionContent.ts';
import type { PagePaneGhostLayer, PagePaneTransition } from '@core/pagepanes/motionStage.ts';

const PAGE_PANE_GHOST_LAYER_CLASS = 'page-pane-ghost-layer';
const PAGE_PANE_GHOST_VIEWPORT_CLASS = 'page-pane-ghost-viewport';
const PAGE_PANE_GHOST_NODE_CLASS = 'page-pane-ghost-node';
const PAGE_PANE_GHOST_FRAME_CLASS = 'page-pane-ghost-frame';
const PAGE_PANE_GHOST_STYLE_SELECTOR = '[style], style, [class]';
type PagePaneGhostStyles = Map<HTMLElement | SVGElement, Record<string, string>>;

interface PagePaneGhostFrame {
    readonly element: HTMLElement;
    readonly box: GeometryBox;
}

const resolvePagePaneGhostFrame = (element: HTMLElement): GeometryBox => {
    const box = measureLayoutBox(element);
    const style = getComputedStyleStrict(element);
    const left = box.left + Number.parseFloat(style.borderLeftWidth);
    const top = box.top + Number.parseFloat(style.borderTopWidth);
    return { ...box, left, top };
};

const PAGE_PANE_GHOST_REFERENCE_PATTERN = /(url\(\s*['"]?#|^#)([^'")\s]+)/g;
const PAGE_PANE_GHOST_SELECTOR_PATTERN = /#([A-Za-z_][\w-]*)/g;

let pagePaneGhostSequence = 0;

const renamePagePaneGhostIds = (ghost: HTMLElement): ReadonlyMap<string, string> => {
    const renamed = new Map<string, string>();
    for (const element of [ghost, ...dom.resolveAll('[id]', ghost)]) {
        if (!element.id) continue;
        pagePaneGhostSequence += 1;
        renamed.set(element.id, `${element.id}--page-pane-ghost-${String(pagePaneGhostSequence)}`);
        element.id = renamed.get(element.id) ?? '';
    }
    if (renamed.size === 0) return renamed;
    for (const style of dom.resolveAll('style', ghost)) {
        const rules = style.textContent ?? '';
        const scoped = rules.replace(PAGE_PANE_GHOST_SELECTOR_PATTERN, (match: string, id: string) => {
            const next = renamed.get(id);
            return next === undefined ? match : `#${next}`;
        });
        if (scoped !== rules) style.textContent = scoped;
    }
    for (const element of [ghost, ...dom.resolveAll('*', ghost)]) {
        for (const attribute of Array.from(element.attributes)) {
            if (['for', 'form', 'list', 'headers', 'aria-labelledby', 'aria-describedby', 'aria-controls', 'aria-owns', 'aria-activedescendant', 'aria-details', 'aria-errormessage', 'aria-flowto'].includes(attribute.name)) {
                element.setAttribute(
                    attribute.name,
                    attribute.value
                        .split(/\s+/u)
                        .map((id) => renamed.get(id) ?? id)
                        .join(' ')
                );
                continue;
            }
            if (!['href', 'xlink:href', 'clip-path', 'mask', 'filter', 'fill', 'stroke', 'marker-start', 'marker-mid', 'marker-end'].includes(attribute.name) || !attribute.value.includes('#')) continue;
            const value = attribute.value.replace(PAGE_PANE_GHOST_REFERENCE_PATTERN, (match: string, prefix: string, id: string) => {
                const next = renamed.get(id);
                return next === undefined ? match : `${prefix}${next}`;
            });
            if (value !== attribute.value) element.setAttribute(attribute.name, value);
        }
    }
    return renamed;
};

const placePagePaneGhost = (ghost: HTMLElement, box: GeometryBox, frame: GeometryBox, styles: PagePaneGhostStyles): void => {
    ghost.classList.add(PAGE_PANE_GHOST_NODE_CLASS);
    styles.set(ghost, {
        ...styles.get(ghost),
        '--page-pane-ghost-left': `${String(box.left - frame.left)}px`,
        '--page-pane-ghost-top': `${String(box.top - frame.top)}px`,
        '--page-pane-ghost-width': `${String(box.width)}px`,
        '--page-pane-ghost-height': `${String(box.height)}px`
    });
};

const clonePagePaneGhost = (element: HTMLElement, deep: boolean, pendingStyles: PagePaneGhostStyles): HTMLElement | null => {
    const ghost = element.cloneNode(deep);
    if (!(ghost instanceof HTMLElement)) return null;
    const originals = deep ? [element, ...dom.resolveAll(PAGE_PANE_GHOST_STYLE_SELECTOR, element)] : [element];
    const copies = deep ? [ghost, ...dom.resolveAll(PAGE_PANE_GHOST_STYLE_SELECTOR, ghost)] : [ghost];
    for (const [index, copy] of copies.entries()) {
        if (copy instanceof HTMLStyleElement) copy.nonce = getCspNonce({ document: copy.ownerDocument }) ?? '';
        if (!(copy instanceof HTMLElement || copy instanceof SVGElement)) continue;
        const original = originals[index];
        if (!original) throw new Error('Replica inline styles lost their source');
        if (!(original instanceof HTMLElement || original instanceof SVGElement)) throw new Error('Replica styles require their source element');
        const styles = captureMutableStyleDeclarations(original);
        copy.removeAttribute('style');
        if (styles === null) continue;
        pendingStyles.set(copy, styles);
    }
    for (const radio of dom.resolveAll('input[type=radio]', ghost)) radio.removeAttribute('name');
    if (ghost instanceof HTMLInputElement && ghost.type === 'radio') ghost.removeAttribute('name');
    if (!deep) ghost.removeAttribute('id');
    return ghost;
};

const preparePagePaneGhostState = (layer: HTMLElement, ghosts: ReadonlyMap<HTMLElement, HTMLElement>, renamed: ReadonlyMap<string, string>, resources: PagePaneTransition['resources']): (() => void) => {
    const requiresPaintReferenceRewriting = dom.resolve('svg[id], svg [id]', layer) !== null;
    const snapshots = Array.from(ghosts).flatMap(([source, ghost]) => {
        const copies = [ghost, ...dom.resolveAll('*', ghost)];
        return [source, ...dom.resolveAll('*', source)].flatMap((original, index) => {
            const copy = copies[index];
            if (copy === undefined) return [];
            const references: Record<string, string> = {};
            if (requiresPaintReferenceRewriting) {
                const style = getComputedStyleStrict(original);
                for (const property of ['clip-path', '-webkit-clip-path', 'filter', 'mask-image', 'fill', 'stroke', 'marker-start', 'marker-mid', 'marker-end']) {
                    const value = style.getPropertyValue(property);
                    const rewritten = value.replace(PAGE_PANE_GHOST_REFERENCE_PATTERN, (match: string, prefix: string, id: string) => {
                        const next = renamed.get(id);
                        return next === undefined ? match : `${prefix}${next}`;
                    });
                    if (rewritten !== value) references[property] = rewritten;
                }
            }
            const value = (original instanceof HTMLInputElement && original.type !== 'file') || original instanceof HTMLTextAreaElement ? original.value : null;
            const checked = original instanceof HTMLInputElement ? { checked: original.checked, indeterminate: original.indeterminate } : null;
            const selected = original instanceof HTMLSelectElement ? Array.from(original.options, (option) => option.selected) : null;
            const scroll = original instanceof HTMLElement ? captureScrollState(original) : [];
            const canvas = original instanceof HTMLCanvasElement && original.width > 0 && original.height > 0;
            if (value === null && checked === null && selected === null && Object.keys(references).length === 0 && scroll.length === 0 && !canvas) return [];
            return [{ original, copy, value, checked, selected, references, scroll }];
        });
    });
    const styles = snapshots.some((snapshot) => Object.keys(snapshot.references).length > 0) ? layer.ownerDocument.createElement('style') : null;
    pagePaneGhostSequence += 1;
    const scope = String(pagePaneGhostSequence);
    if (styles !== null) {
        styles.nonce = getCspNonce({ document: layer.ownerDocument }) ?? '';
        layer.setAttribute('data-page-pane-ghost-scope', scope);
        resources.track(() => styles.remove());
        layer.append(styles);
    }
    return () => {
        for (const [index, { original, copy, value, checked, selected, references, scroll }] of snapshots.entries()) {
            if (Object.keys(references).length > 0) {
                const sheet = styles?.sheet;
                if (!sheet) throw new Error('Replica references require their mounted stylesheet');
                copy.setAttribute('data-page-pane-ghost-reference', String(index));
                const ruleIndex = sheet.insertRule(`[data-page-pane-ghost-scope="${scope}"] [data-page-pane-ghost-reference="${String(index)}"] {}`, sheet.cssRules.length);
                const rule = sheet.cssRules.item(ruleIndex);
                if (!(rule instanceof CSSStyleRule)) throw new Error('Replica references require a declaration rule');
                for (const [property, reference] of Object.entries(references)) rule.style.setProperty(property, reference, 'important');
            }
            const position = scroll[0];
            if (position !== undefined) copy.scrollTo({ left: position.left, top: position.top, behavior: 'instant' });
            if (value !== null && (copy instanceof HTMLInputElement || copy instanceof HTMLTextAreaElement)) copy.value = value;
            if (checked && copy instanceof HTMLInputElement) {
                copy.checked = checked.checked;
                copy.indeterminate = checked.indeterminate;
            }
            if (selected && copy instanceof HTMLSelectElement) {
                if (!copy.multiple) setSelectSelectedIndexAndSyncDefault(copy, selected.indexOf(true));
                else {
                    for (const [index, option] of Array.from(copy.options).entries()) option.selected = selected[index] === true;
                    syncSelectDefaultSelectedToCurrent(copy);
                }
            }
            if (!(original instanceof HTMLCanvasElement) || !(copy instanceof HTMLCanvasElement) || original.width === 0 || original.height === 0) continue;
            copy.width = original.width;
            copy.height = original.height;
            copy.getContext('2d')?.drawImage(original, 0, 0);
        }
    };
};

const resolvePagePaneGhostParent = (element: HTMLElement, nodes: Map<HTMLElement, PagePaneGhostFrame>, styles: PagePaneGhostStyles): PagePaneGhostFrame | null => {
    const parent = element.parentElement;
    if (parent === null) return null;
    const existing = nodes.get(parent);
    if (existing !== undefined) return existing;
    const ancestor = resolvePagePaneGhostParent(parent, nodes, styles);
    const ghost = ancestor === null ? null : clonePagePaneGhost(parent, false, styles);
    if (ancestor === null || ghost === null) return null;
    const contents = getComputedStyleStrict(parent).display === 'contents';
    placePagePaneGhost(ghost, contents ? ancestor.box : measureLayoutBox(parent), ancestor.box, styles);
    ghost.classList.add(PAGE_PANE_GHOST_FRAME_CLASS);
    ancestor.element.append(ghost);
    const frame = { element: ghost, box: contents ? ancestor.box : resolvePagePaneGhostFrame(parent) };
    nodes.set(parent, frame);
    return frame;
};

const settlePagePaneGhostAnimations = (layers: readonly PagePaneGhostLayer[]): void => {
    const animations = layers.flatMap((layer) => layer.element.getAnimations({ subtree: true }));
    for (const animation of animations) {
        if (Number.isFinite(animation.effect?.getComputedTiming().endTime ?? Infinity)) animation.finish();
    }
};

const placePagePaneGhostViewport = (layer: PagePaneGhostLayer, outletFrame: GeometryBox, pendingStyles: PagePaneGhostStyles | null = null): void => {
    const rootFrame = resolvePagePaneGhostFrame(layer.root);
    const styles = {
        '--page-pane-ghost-viewport-inline-start': `${String(getComputedStyleStrict(layer.root).direction === 'rtl' ? rootFrame.right - outletFrame.right : outletFrame.left - rootFrame.left)}px`,
        '--page-pane-ghost-viewport-top': `${String(outletFrame.top - rootFrame.top)}px`,
        '--page-pane-ghost-viewport-width': `${String(outletFrame.width)}px`,
        '--page-pane-ghost-viewport-height': `${String(Math.max(layer.viewportHeight, outletFrame.height, rootFrame.height))}px`
    };
    if (pendingStyles) pendingStyles.set(layer.viewport, { ...pendingStyles.get(layer.viewport), ...styles });
    else dom.setStyles(layer.viewport, styles);
};

const stagePagePaneGhostRoot = (transition: PagePaneTransition, root: HTMLElement, items: PagePaneItemPositions, styles: PagePaneGhostStyles): (() => void) | null => {
    const section = resolvePagePaneSection(root);
    const outlet = section?.parentElement ?? null;
    if (section === null || outlet === null) return null;
    const viewport = measureLayoutBox(section);
    const visible = selectPagePaneGhostItems(section, items.keys(), viewport);
    if (visible.length === 0) return null;
    const sectionGhost = clonePagePaneGhost(section, false, styles);
    if (sectionGhost === null) return null;
    const outletFrame = resolvePagePaneGhostFrame(outlet);
    const origin = measurePagePaneItemOrigin(section);
    const layer: PagePaneGhostLayer = { element: outlet.ownerDocument.createElement('div'), viewport: outlet.ownerDocument.createElement('div'), viewportHeight: outletFrame.height, root, left: origin.left - outletFrame.left, top: origin.top - outletFrame.top, ghosts: new Map() };
    layer.viewport.className = PAGE_PANE_GHOST_VIEWPORT_CLASS;
    layer.viewport.inert = true;
    layer.viewport.setAttribute('aria-hidden', 'true');
    const viewportStyle = getComputedStyleStrict(outlet);
    styles.set(layer.viewport, {
        '--layout-top-offset': viewportStyle.getPropertyValue('--layout-top-offset'),
        '--layout-section-offset': viewportStyle.getPropertyValue('--layout-section-offset'),
        '--layout-content-height': viewportStyle.getPropertyValue('--layout-content-height')
    });
    placePagePaneGhostViewport(layer, outletFrame, styles);
    layer.element.className = PAGE_PANE_GHOST_LAYER_CLASS;
    layer.element.inert = true;
    layer.element.setAttribute('data-presence-suspended', '');
    layer.element.setAttribute('aria-hidden', 'true');
    styles.set(layer.element, { '--page-pane-ghost-width': `${String(measureUiViewport(section).width)}px`, '--page-pane-ghost-height': `${String(outletFrame.height)}px` });
    sectionGhost.removeAttribute('data-section');
    sectionGhost.dataset['pageScope'] = section.dataset['section'] ?? '';
    placePagePaneGhost(sectionGhost, viewport, outletFrame, styles);
    layer.element.append(sectionGhost);
    const nodes = new Map<HTMLElement, PagePaneGhostFrame>([[section, { element: sectionGhost, box: viewport }]]);
    for (const item of visible) {
        const parent = resolvePagePaneGhostParent(item, nodes, styles);
        const ghost = clonePagePaneGhost(item, true, styles);
        if (parent === null || ghost === null) continue;
        placePagePaneGhost(ghost, measureLayoutBox(item), parent.box, styles);
        const style = getComputedStyleStrict(item);
        styles.set(ghost, { ...styles.get(ghost), '--page-pane-ghost-overflow-x': style.overflowX, '--page-pane-ghost-overflow-y': style.overflowY });
        parent.element.append(ghost);
        layer.ghosts.set(item, ghost);
    }
    const renamed = renamePagePaneGhostIds(layer.element);
    const copyState = preparePagePaneGhostState(layer.element, layer.ghosts, renamed, transition.resources);
    for (const frame of dom.resolveAll('[data-presence-morph]', layer.element)) frame.removeAttribute('data-presence-morph');
    transition.ghostLayers.push(layer);
    layer.viewport.append(layer.element);
    return () => {
        root.append(layer.viewport);
        copyState();
    };
};

const stagePagePaneGhosts = (transition: PagePaneTransition, roots: Iterable<HTMLElement>): void => {
    const styles: PagePaneGhostStyles = new Map();
    const mounts: Array<() => void> = [];
    for (const root of roots) {
        const items = transition.items.get(root);
        const mount = items !== undefined && items.size > 0 ? stagePagePaneGhostRoot(transition, root, items, styles) : null;
        if (mount) mounts.push(mount);
    }
    for (const [element, properties] of styles) {
        transition.resources.track(createDynamicStyleScope(element));
        dom.setStyles(element, properties);
    }
    for (const mount of mounts) mount();
    settlePagePaneGhostAnimations(transition.ghostLayers);
};

const animatePagePaneGhostLayer = (transition: PagePaneTransition, layer: PagePaneGhostLayer, target: PagePaneItemPositions | undefined, timing: KeyframeAnimationOptions, crossfadeEasing: string): boolean => {
    const origin = transition.items.get(layer.root);
    const section = resolvePagePaneSection(layer.root);
    const outlet = section?.parentElement ?? null;
    if (section === null || outlet === null) return false;
    for (const [item, ghost] of layer.ghosts) {
        const start = origin?.get(item);
        const end = target?.get(item);
        if (start === undefined || (end !== undefined && !shouldCrossfadePagePaneItem(start, end))) {
            ghost.remove();
            layer.ghosts.delete(item);
            continue;
        }
        if (end === undefined) continue;
        const morphable = !item.classList.contains('page-header-panel') && isPagePaneItemMorphable(start, end);
        const rtl = getComputedStyleStrict(item).direction === 'rtl';
        const shift = !morphable && rtl ? end.x + end.width - start.x - start.width : end.x - start.x;
        transition.deferred.push(() =>
            ghost.animate(
                [
                    { translate: '0 0', scale: '1 1', transformOrigin: 'left top' },
                    { translate: `${String(shift)}px ${String(end.y - start.y)}px`, scale: morphable ? resolvePagePaneItemScale(end, start) : '1 1', transformOrigin: 'left top' }
                ],
                timing
            )
        );
    }
    if (layer.ghosts.size === 0) return false;
    const frame = resolvePagePaneGhostFrame(outlet);
    placePagePaneGhostViewport(layer, frame);
    const current = measurePagePaneItemOrigin(section);
    dom.setStyles(layer.element, { '--page-pane-ghost-shift-x': `${String(current.left - frame.left - layer.left)}px`, '--page-pane-ghost-shift-y': `${String(current.top - frame.top - layer.top)}px` });
    stagePagePaneCrossfade(transition.choreography, layer.element, [1, 0, 0], timing, crossfadeEasing);
    return true;
};

const animatePagePaneGhosts = (transition: PagePaneTransition, targets: ReadonlyMap<HTMLElement, PagePaneItemPositions>, timing: KeyframeAnimationOptions, crossfadeEasing: string): void => {
    const retained: PagePaneGhostLayer[] = [];
    for (const layer of transition.ghostLayers) {
        if (!animatePagePaneGhostLayer(transition, layer, targets.get(layer.root), timing, crossfadeEasing)) {
            layer.viewport.remove();
            continue;
        }
        retained.push(layer);
    }
    transition.ghostLayers.splice(0, transition.ghostLayers.length, ...retained);
};

export { animatePagePaneGhosts, stagePagePaneGhosts };
