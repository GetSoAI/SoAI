/* SoAI - Keyed chat attachment preview reconciler [frontend/assets/ts/features/chat/chatuimanager/attachmentPreviewReconciler.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { replaceContentWithFade } from '@core/animations/contentReplacement.ts';
import { dom } from '@core/dom/dom.ts';
import { insertWithPresence, isPresenceExiting, removeWithPresence } from '@core/animations/presence/public.ts';
import { parseSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { reconcileChildNodes } from '@core/dom/childNodeReconciliation.ts';
import { computeHash } from '@core/primitives/hash.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { hasAttachmentThumbnail, preserveStableAttachmentThumbnailVisuals } from '@features/chat/attachments/attachmentThumbnailDom.ts';

interface AttachmentPreviewReconcilerContext {
    dependencies: {
        dom: {
            getDocument: () => Document;
        };
        updateAttribute: (element: Element, attr: string, value: string | null) => void;
    };
}

type AttachmentPreviewEntry = {
    id: string;
    html: TrustedHtml;
};

type AttachmentPreviewReconciliation = {
    thumbnailsChanged: boolean;
    structureChanged: boolean;
};

const ATTACHMENT_UI_ID_ATTRIBUTE = 'data-attachment-ui-id';
const ATTACHMENT_SIGNATURE_ATTRIBUTE = 'data-attachment-render-signature';
const PRESENCE_ATTRIBUTE = 'data-presence';
const PRESENCE_ATOMIC_ATTRIBUTE = 'data-presence-atomic';
const PRESENCE_VISUAL_ONLY_ATTRIBUTE = 'data-presence-visual-only';

const resolveEntrySignature = (entry: AttachmentPreviewEntry): string => `${String(entry.html.html.length)}:${computeHash(entry.html.html).toString(36)}`;

const createEntryElement = (context: AttachmentPreviewReconcilerContext, entry: AttachmentPreviewEntry, signature: string, layoutMotion: boolean): HTMLElement => {
    const documentRef = context.dependencies.dom.getDocument();
    const element = parseSingleRootElement({ documentRef, html: entry.html, context: documentRef });
    if (element === null) {
        throw new Error('Attachment preview entry must render one HTMLElement root');
    }
    context.dependencies.updateAttribute(element, ATTACHMENT_UI_ID_ATTRIBUTE, entry.id);
    context.dependencies.updateAttribute(element, ATTACHMENT_SIGNATURE_ATTRIBUTE, signature);
    context.dependencies.updateAttribute(element, PRESENCE_ATTRIBUTE, '');
    context.dependencies.updateAttribute(element, PRESENCE_ATOMIC_ATTRIBUTE, '');
    if (!layoutMotion) context.dependencies.updateAttribute(element, PRESENCE_VISUAL_ONLY_ATTRIBUTE, '');
    return element;
};

const collectExistingElements = (preview: HTMLElement): Map<string, HTMLElement> => {
    const elements = new Map<string, HTMLElement>();
    for (const child of preview.children) {
        if (!(child instanceof HTMLElement)) {
            continue;
        }
        const id = child.getAttribute(ATTACHMENT_UI_ID_ATTRIBUTE);
        if (id === null || !id.trim()) {
            removeWithPresence(child);
            continue;
        }
        elements.set(id, child);
    }
    return elements;
};

const patchEntryElement = (context: AttachmentPreviewReconcilerContext, current: HTMLElement, next: HTMLElement): boolean => {
    if (current.tagName !== next.tagName) {
        const entryId = current.getAttribute(ATTACHMENT_UI_ID_ATTRIBUTE) ?? 'untracked';
        throw new Error(`Attachment preview entry root element type changed for ${entryId}: ${current.tagName} -> ${next.tagName}`);
    }
    for (const name of current.getAttributeNames()) {
        if (!next.hasAttribute(name) && name !== 'style' && name !== 'data-presence-state' && name !== 'inert') {
            context.dependencies.updateAttribute(current, name, null);
        }
    }
    for (const name of next.getAttributeNames()) {
        const value = next.getAttribute(name);
        if (value === null) {
            throw new Error('Attachment preview entry attribute disappeared while patching');
        }
        context.dependencies.updateAttribute(current, name, value);
    }
    const thumbnailPreserved = hasAttachmentThumbnail(current) && preserveStableAttachmentThumbnailVisuals(current, next, 'clone') > 0;
    const status = dom.resolve('.file-status', current);
    const nextStatus = dom.resolve('.file-status', next);
    reconcileChildNodes(current, Array.from(next.childNodes), {
        patchChildren: (target, source) => (target === status && source === nextStatus ? false : null)
    });
    if (status && nextStatus) {
        if (current.contains(nextStatus)) nextStatus.replaceWith(status);
        replaceContentWithFade(status, nextStatus.innerHTML, () => reconcileChildNodes(status, Array.from(nextStatus.childNodes)), status.innerHTML);
    }
    return !thumbnailPreserved && hasAttachmentThumbnail(current);
};

const reconcileAttachmentPreview = (context: AttachmentPreviewReconcilerContext, preview: HTMLElement, entries: readonly AttachmentPreviewEntry[], animate = false): AttachmentPreviewReconciliation => {
    const layoutMotion = preview.classList.contains('chat-draft-items');
    const existing = collectExistingElements(preview);
    const retainedIds = new Set(entries.map(({ id }) => id));
    let thumbnailsChanged = false;
    let structureChanged = false;
    for (const [id, element] of existing) {
        if (retainedIds.has(id) || isPresenceExiting(element)) continue;
        removeWithPresence(element);
        structureChanged = true;
    }
    let anchor = preview.firstElementChild;
    for (const entry of entries) {
        while (anchor instanceof HTMLElement && isPresenceExiting(anchor)) anchor = anchor.nextElementSibling;
        const current = existing.get(entry.id);
        const signature = resolveEntrySignature(entry);
        const element = current ?? createEntryElement(context, entry, signature, layoutMotion);
        if (current === undefined) {
            thumbnailsChanged = hasAttachmentThumbnail(element) || thumbnailsChanged;
            insertWithPresence(preview, element, anchor, animate);
            structureChanged = true;
        } else {
            if (isPresenceExiting(current)) {
                insertWithPresence(preview, current, anchor, animate);
                structureChanged = true;
            }
            if (current.getAttribute(ATTACHMENT_SIGNATURE_ATTRIBUTE) !== signature) {
                thumbnailsChanged = patchEntryElement(context, current, createEntryElement(context, entry, signature, layoutMotion)) || thumbnailsChanged;
            }
            if (anchor !== current) {
                preview.insertBefore(current, anchor);
                structureChanged = true;
            }
        }
        anchor = element.nextElementSibling;
    }
    return { thumbnailsChanged, structureChanged };
};

export { ATTACHMENT_UI_ID_ATTRIBUTE, reconcileAttachmentPreview };
export type { AttachmentPreviewEntry, AttachmentPreviewReconciliation };
