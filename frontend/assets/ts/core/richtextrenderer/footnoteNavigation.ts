/* SoAI - Scoped rich-text footnote navigation [frontend/assets/ts/core/richtextrenderer/footnoteNavigation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { syncAttributeValue } from '@core/dom/patching.ts';
import { dom } from '@core/dom/dom.ts';
import { bindDataActionListener } from '@core/dom/dataActionBinding.ts';
import { generateSecureId } from '@core/primitives/idGenerator.ts';
import { RICH_TEXT_FOOTNOTE_ACTION } from '@core/richtextrenderer/constants.ts';

const scopes = new WeakMap<HTMLElement, string>();

const prepareRichTextFootnotes = (owner: HTMLElement): void => {
    const references = dom.resolveAll('a[data-footnote-reference]', owner).filter((element): element is HTMLAnchorElement => element instanceof HTMLAnchorElement);
    const sections = dom.resolveAll('.footnotes-section', owner).filter((element): element is HTMLElement => element instanceof HTMLElement);
    if (references.length === 0 && sections.length === 0) return;
    let scope = scopes.get(owner);
    if (scope === undefined) {
        scope = generateSecureId({ prefix: 'footnote', format: 'hex', separator: '-' });
        scopes.set(owner, scope);
    }
    syncAttributeValue(owner, 'data-footnote-owner', scope);
    const destinations = new Map<HTMLElement, Map<string, HTMLElement>>();
    const firstReferences = new Map<HTMLElement, Map<string, string>>();
    sections.forEach((section, sectionIndex) => {
        const definitions = new Map<string, HTMLElement>();
        dom.resolveAll('[data-footnote-definition]', section)
            .filter((element): element is HTMLElement => element instanceof HTMLElement)
            .forEach((definition, index) => {
                const key = definition.getAttribute('data-footnote-definition');
                if (key === null) return;
                syncAttributeValue(definition, 'id', `${scope}-note-${sectionIndex}-${index}`);
                syncAttributeValue(definition, 'tabindex', '-1');
                definitions.set(key, definition);
            });
        destinations.set(section, definitions);
        firstReferences.set(section, new Map());
    });
    const referenceOwners = new Map<string, { key: string | null; section: HTMLElement | undefined }>();
    let sectionIndex = 0;
    references.forEach((reference, index) => {
        while (sectionIndex < sections.length) {
            const section = sections[sectionIndex];
            if (section === undefined || section.contains(reference) || !(section.compareDocumentPosition(reference) & Node.DOCUMENT_POSITION_FOLLOWING)) break;
            sectionIndex += 1;
        }
        const section = sections[sectionIndex];
        const key = reference.getAttribute('data-footnote-reference');
        syncAttributeValue(reference, 'id', `${scope}-reference-${index}`);
        referenceOwners.set(reference.id, { key, section });
        const destination = section === undefined || key === null ? undefined : destinations.get(section)?.get(key);
        syncAttributeValue(reference, 'href', `#${destination?.id ?? `${scope}-missing-${index}`}`);
        if (section !== undefined && key !== null) {
            const first = firstReferences.get(section);
            if (first !== undefined && !first.has(key)) first.set(key, reference.id);
        }
    });
    sections.forEach((section, index) => {
        dom.resolveAll('a[data-footnote-backref]', section)
            .filter((element): element is HTMLAnchorElement => element instanceof HTMLAnchorElement)
            .forEach((backref) => {
                const key = backref.getAttribute('data-footnote-backref');
                const target = key === null ? undefined : firstReferences.get(section)?.get(key);
                const previous = backref.getAttribute('href')?.slice(1);
                const previousOwner = previous === undefined ? undefined : referenceOwners.get(previous);
                const retained = previousOwner?.key === key && previousOwner?.section === section;
                if (!retained) syncAttributeValue(backref, 'href', `#${target ?? `${scope}-missing-backref-${index}`}`);
            });
    });
};

const bindRichTextFootnoteNavigation = (root: HTMLElement, signal: AbortSignal, ownerSelector: string, revealTarget: (target: HTMLElement) => void): void => {
    bindDataActionListener({
        root,
        signal,
        eventType: 'click',
        preventDefault: 'always',
        stopPropagation: true,
        isAction: (value): value is typeof RICH_TEXT_FOOTNOTE_ACTION => value === RICH_TEXT_FOOTNOTE_ACTION,
        onAction: ({ actionElement }) => {
            const owner = actionElement.closest(ownerSelector);
            if (!(owner instanceof HTMLElement) || !root.contains(owner)) return;
            prepareRichTextFootnotes(owner);
            const targetId = actionElement.getAttribute('href')?.slice(1);
            if (!targetId) return;
            const target = owner.ownerDocument.getElementById(targetId);
            if (!(target instanceof HTMLElement) || !owner.contains(target)) return;
            if (actionElement.hasAttribute('data-footnote-reference')) {
                dom.resolve('a[data-footnote-backref]', target)?.setAttribute('href', `#${actionElement.id}`);
            }
            target.focus({ preventScroll: true });
            revealTarget(target);
        }
    });
};

export { prepareRichTextFootnotes, bindRichTextFootnoteNavigation };
