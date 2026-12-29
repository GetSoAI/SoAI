/* SoAI - Presence-animated keyed list reconciliation with stable row striping [frontend/assets/ts/core/animations/presence/presenceList.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, removeWithPresence } from '@core/animations/presence/presenceDom.ts';
import { isRendered } from '@core/animations/presence/presenceGeometry.ts';
import { deferUntilPresenceEntersSettle, deferUntilPresenceExitsSettle } from '@core/animations/presence/presenceMotion.ts';
import { isPresenceExiting, reconcilePresenceExit } from '@core/animations/presence/presenceTransitions.ts';
import { optionalTrimmedDataAttribute } from '@core/dom/attributes.ts';
import { reconcileChildNodes } from '@core/dom/childNodeReconciliation.ts';
import { CHECKERBOARD_CLASS_NAMES, syncStableCheckerboardClasses } from '@core/dom/checkerboardAssignment.ts';
import { createHtmlFragment } from '@core/dom/html.ts';
import { patchOrderedChildren } from '@core/dom/orderedChildPatching.ts';
import { syncElementShellAttributes } from '@core/dom/elementShellSynchronization.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import type { TrustedHtml } from '@core/security/public.ts';

interface PresenceListReconcileArguments {
    list: HTMLElement;
    rowsHtml: TrustedHtml;
    emptyStateHtml: TrustedHtml;
    resolveRowKey: (row: HTMLElement) => string | null;
    stripeRows?: boolean;
}

const KEYED_CHILDREN_ATTRIBUTE = 'data-presence-keyed';
const PRESENCE_SIGNATURE_ATTRIBUTE = 'data-presence-signature';
const populatedLists = new WeakSet<HTMLElement>();
const pendingKeyedSources = new WeakMap<HTMLElement, HTMLElement>();

const canAnimateListInsertions = (list: HTMLElement): boolean => populatedLists.has(list) && isRendered(list);

const parseListChildren = (list: HTMLElement, html: TrustedHtml): HTMLElement => {
    const parent = list.ownerDocument.createElement('div');
    parent.appendChild(createHtmlFragment({ documentRef: list.ownerDocument, html: html.html, context: list }));
    return parent;
};

const resolveSettledChildren = (list: HTMLElement): HTMLElement[] => Array.from(list.children).filter((child): child is HTMLElement => child instanceof HTMLElement && !isPresenceExiting(child));

interface PresenceChildrenPatch {
    parent: HTMLElement;
    createdParent: HTMLElement;
    resolveKey: (child: HTMLElement) => string | null;
    removeChild: (child: HTMLElement) => void;
    animateInsertions: boolean;
}

const resolvePresenceKey = (child: HTMLElement): string | null => optionalTrimmedDataAttribute(child, 'presence-key') ?? null;

const flushPendingKeyedChildren = (target: HTMLElement): void => {
    const source = pendingKeyedSources.get(target);
    pendingKeyedSources.delete(target);
    if (source && target.isConnected && !isPresenceExiting(target)) patchKeyedChildren(target, source);
};

const patchNestedKeyedChildren = (target: Element, source: Element): boolean | null => {
    if (!(target instanceof HTMLElement && source instanceof HTMLElement && target.hasAttribute(KEYED_CHILDREN_ATTRIBUTE))) return null;
    const alreadyWaiting = pendingKeyedSources.has(target);
    pendingKeyedSources.set(target, source);
    if (alreadyWaiting || deferUntilPresenceEntersSettle(target, () => flushPendingKeyedChildren(target))) return false;
    pendingKeyedSources.delete(target);
    return patchKeyedChildren(target, source);
};

const hasMatchingPresenceSignature = (existingRow: HTMLElement, createdRow: HTMLElement): boolean => {
    const signature = createdRow.getAttribute(PRESENCE_SIGNATURE_ATTRIBUTE);
    return signature !== null && existingRow.getAttribute(PRESENCE_SIGNATURE_ATTRIBUTE) === signature;
};

const patchPresenceElement = (existingRow: HTMLElement, createdRow: HTMLElement): boolean => {
    if (hasMatchingPresenceSignature(existingRow, createdRow)) {
        reconcilePresenceExit(existingRow, createdRow);
        return false;
    }
    const shellChanged = syncElementShellAttributes({ target: existingRow, source: createdRow, preservedClassNames: CHECKERBOARD_CLASS_NAMES });
    reconcilePresenceExit(existingRow, createdRow);
    const childrenChanged = patchNestedKeyedChildren(existingRow, createdRow) ?? (existingRow.innerHTML !== createdRow.innerHTML && reconcileChildNodes(existingRow, Array.from(createdRow.childNodes), { patchChildren: patchNestedKeyedChildren, reconcileElementShell: reconcilePresenceExit }));
    return shellChanged || childrenChanged;
};

const patchPresenceChildren = (inputArguments: PresenceChildrenPatch): boolean =>
    patchOrderedChildren({
        existingParent: inputArguments.parent,
        createdParent: inputArguments.createdParent,
        resolveChildKey: inputArguments.resolveKey,
        insertChild(parent, row, anchor): HTMLElement {
            insertWithPresence(parent, row, anchor, inputArguments.animateInsertions);
            return row;
        },
        patchChild: patchPresenceElement,
        removeChild: inputArguments.removeChild,
        replaceUnsupportedChildren(): boolean {
            inputArguments.parent.replaceChildren(...Array.from(inputArguments.createdParent.children));
            return true;
        },
        isChildDetaching: isPresenceExiting
    });

const patchKeyedChildren = (existingParent: HTMLElement, createdParent: HTMLElement): boolean => patchPresenceChildren({ parent: existingParent, createdParent, resolveKey: resolvePresenceKey, removeChild: removeWithPresence, animateInsertions: isRendered(existingParent) });

const showEmptyState = (inputArguments: PresenceListReconcileArguments, animate: boolean): void => {
    const { list, resolveRowKey } = inputArguments;
    const emptyState = parseListChildren(list, inputArguments.emptyStateHtml).firstElementChild;
    if (!(emptyState instanceof HTMLElement)) {
        throw new Error('Presence list empty state markup must render one element');
    }
    const settledChildren = resolveSettledChildren(list);
    for (const child of settledChildren) {
        if (resolveRowKey(child) !== null) removeWithPresence(child);
    }
    const existingEmptyState = settledChildren.find((child) => resolveRowKey(child) === null);
    if (existingEmptyState) {
        patchPresenceElement(existingEmptyState, emptyState);
        return;
    }
    const insertEmptyState = (): void => {
        if (resolveSettledChildren(list).length === 0) insertWithPresence(list, emptyState, null, animate);
    };
    const lastExitingChild = Array.from(list.children)
        .reverse()
        .find((child): child is HTMLElement => child instanceof HTMLElement && isPresenceExiting(child));
    if (!lastExitingChild || !deferUntilPresenceExitsSettle(lastExitingChild, insertEmptyState)) insertEmptyState();
};

const reconcilePresenceList = (inputArguments: PresenceListReconcileArguments): void => {
    const { list, resolveRowKey } = inputArguments;
    const createdParent = parseListChildren(list, inputArguments.rowsHtml);
    const animate = canAnimateListInsertions(list);
    populatedLists.add(list);
    if (createdParent.childElementCount === 0) {
        showEmptyState(inputArguments, animate);
        return;
    }
    for (const child of resolveSettledChildren(list)) {
        if (resolveRowKey(child) === null) removeWithPresence(child);
    }
    let listBounds: { top: number; bottom: number } | null = null;
    const removeListRow = (row: HTMLElement): void => {
        listBounds ??= measureLayoutBox(list);
        const rowBounds = measureLayoutBox(row);
        if (rowBounds.bottom > listBounds.top && rowBounds.top < listBounds.bottom) removeWithPresence(row);
        else row.remove();
    };
    patchPresenceChildren({ parent: list, createdParent, resolveKey: resolveRowKey, removeChild: removeListRow, animateInsertions: animate });
    if (inputArguments.stripeRows !== false) syncStableCheckerboardClasses(resolveSettledChildren(list));
};

export { PRESENCE_SIGNATURE_ATTRIBUTE, reconcilePresenceList };
export type { PresenceListReconcileArguments };
