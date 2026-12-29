/* SoAI - Chat feature assistant inline media card preservation [frontend/assets/ts/features/chat/message/assistantInlineMediaCardPreservation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { isAbsoluteHttpUrl } from '@core/security/public.ts';
import { applyInlineMediaCardIdentity, readInlineMediaCardIdentity, resolveInlineMediaCardIdentityKey, resolveInlineMediaRemoteUrlIdentity, resolveInlineMediaTokenIdentity, type InlineMediaCardIdentity } from '@features/chat/message/enhancers/inlineMultimediaCardDataset.ts';
import { collectInlineMediaCardElements } from '@features/chat/message/enhancers/inlineMultimediaCardQueries.ts';
import { resolveEligibleInlineMediaRemoteAnchorHref } from '@features/chat/message/enhancers/inlineMultimediaDomSafety.ts';
import { createInlineMediaPendingCard } from '@features/chat/message/enhancers/inlineMultimediaPendingCard.ts';
import { replaceInlineMediaTokensWithRenderer, type InlineMediaToken } from '@features/chat/message/enhancers/inlineMultimediaTokenParsing.ts';

type InlineMediaCardPreservation = {
    cardsByIdentity: Map<string, HTMLElement[]>;
};
type RemoteAnchorCardResolver = (identityKey: string | null) => HTMLElement | null;
type InlineMediaCardResolver = (identity: InlineMediaCardIdentity) => HTMLElement | null;

const isRemoteUrl = (value: string | null): value is string => isAbsoluteHttpUrl(value);

const resolveInlineMediaCardIdentityKeys = (identity: InlineMediaCardIdentity): string[] => {
    const keys: string[] = [];
    const primaryKey = resolveInlineMediaCardIdentityKey(identity);
    if (primaryKey) {
        keys.push(primaryKey);
    }
    const remoteTarget = isRemoteUrl(identity.remoteUrl) ? identity.remoteUrl : identity.tokenType === 'remote_url' && isRemoteUrl(identity.tokenTarget) ? identity.tokenTarget : null;
    if (remoteTarget) {
        const remoteKey = resolveInlineMediaCardIdentityKey(resolveInlineMediaRemoteUrlIdentity(remoteTarget));
        if (remoteKey && !keys.includes(remoteKey)) {
            keys.push(remoteKey);
        }
    }
    return keys;
};

const collectInlineMediaCardPreservation = (roots: readonly HTMLElement[]): InlineMediaCardPreservation => {
    const preservation: InlineMediaCardPreservation = {
        cardsByIdentity: new Map()
    };
    for (const card of roots.flatMap(collectInlineMediaCardElements)) {
        for (const identityKey of resolveInlineMediaCardIdentityKeys(readInlineMediaCardIdentity(card))) {
            const queue = preservation.cardsByIdentity.get(identityKey);
            if (queue) {
                queue.push(card);
                continue;
            }
            preservation.cardsByIdentity.set(identityKey, [card]);
        }
    }
    return preservation;
};

const removeInlineMediaCardFromQueues = (preservation: InlineMediaCardPreservation, card: HTMLElement): void => {
    for (const identityKey of resolveInlineMediaCardIdentityKeys(readInlineMediaCardIdentity(card))) {
        const queue = preservation.cardsByIdentity.get(identityKey) ?? null;
        if (!queue) {
            continue;
        }
        const index = queue.indexOf(card);
        if (index < 0) {
            continue;
        }
        queue.splice(index, 1);
        if (queue.length === 0) {
            preservation.cardsByIdentity.delete(identityKey);
        }
    }
};

const consumePreservedInlineMediaCard = (preservation: InlineMediaCardPreservation, identityKey: string | null): HTMLElement | null => {
    if (!identityKey) {
        return null;
    }
    const queue = preservation.cardsByIdentity.get(identityKey) ?? null;
    if (!queue || queue.length <= 0) {
        return null;
    }
    while (queue.length > 0) {
        const card = queue.shift() ?? null;
        if (!card) {
            continue;
        }
        removeInlineMediaCardFromQueues(preservation, card);
        if (queue.length === 0) {
            preservation.cardsByIdentity.delete(identityKey);
        }
        if (!card.isConnected) {
            continue;
        }
        return card;
    }
    preservation.cardsByIdentity.delete(identityKey);
    return null;
};

const consumePreservedInlineMediaCardByIdentity = (preservation: InlineMediaCardPreservation, identity: InlineMediaCardIdentity): HTMLElement | null => {
    for (const identityKey of resolveInlineMediaCardIdentityKeys(identity)) {
        const card = consumePreservedInlineMediaCard(preservation, identityKey);
        if (card) {
            return card;
        }
    }
    return null;
};

const discardInlineMediaCardsFromPreservation = (root: HTMLElement, preservation: InlineMediaCardPreservation): void => {
    for (const card of collectInlineMediaCardElements(root)) {
        removeInlineMediaCardFromQueues(preservation, card);
    }
};

const replaceNodeWithPreservedInlineMediaCard = (target: Node, preservedCard: HTMLElement): void => {
    const parent = target.parentNode;
    if (!parent) {
        throw new Error('Inline media card preservation requires an attached replacement target.');
    }
    parent.insertBefore(preservedCard, target);
    parent.removeChild(target);
};

const cloneInlineMediaCard = (card: HTMLElement): HTMLElement => {
    const cloned = card.cloneNode(true);
    if (!(cloned instanceof HTMLElement)) {
        throw new Error('Inline media card preservation failed to clone a card element.');
    }
    return cloned;
};

const cloneInlineMediaCardPreservation = (preservation: InlineMediaCardPreservation, retainedRoot?: HTMLElement): InlineMediaCardPreservation => {
    const cloned: InlineMediaCardPreservation = {
        cardsByIdentity: new Map()
    };
    for (const [identityKey, cards] of preservation.cardsByIdentity.entries()) {
        const ordered = [...cards];
        if (retainedRoot !== undefined) ordered.sort((left, right) => Number(retainedRoot.contains(right)) - Number(retainedRoot.contains(left)));
        cloned.cardsByIdentity.set(identityKey, ordered);
    }
    return cloned;
};

const replaceRenderedInlineMediaCards = (container: HTMLElement, resolveCard: InlineMediaCardResolver): void => {
    for (const card of collectInlineMediaCardElements(container)) {
        const preservedCard = resolveCard(readInlineMediaCardIdentity(card));
        if (!preservedCard || preservedCard === card) {
            continue;
        }
        replaceNodeWithPreservedInlineMediaCard(card, preservedCard);
    }
};

const restoreInlineMediaTokens = (container: HTMLElement, preservation: InlineMediaCardPreservation): void => {
    replaceInlineMediaTokensWithRenderer(container, {
        includeStreamingTail: false,
        maxTokens: null,
        requireConnectedNodes: true,
        renderToken: (doc, token) => {
            return consumePreservedInlineMediaCardByIdentity(preservation, resolveInlineMediaTokenIdentity(token)) ?? renderMissingPreservedInlineMediaToken(doc, token);
        }
    });
};

const renderMissingPreservedInlineMediaToken = (doc: Document, token: InlineMediaToken): HTMLElement => {
    return createInlineMediaPendingCard(doc, {
        type: token.type,
        target: token.target,
        label: token.label,
        raw: token.raw
    });
};

const replacePreservedInlineMediaRemoteAnchors = (container: HTMLElement, resolveCard: RemoteAnchorCardResolver): void => {
    const anchors = dom.resolveAll('a[href]', container);
    for (const anchor of anchors) {
        if (!(anchor instanceof HTMLAnchorElement)) {
            continue;
        }
        const href = resolveEligibleInlineMediaRemoteAnchorHref(anchor);
        if (href === null) {
            continue;
        }
        const preservedCard = resolveCard(resolveInlineMediaCardIdentityKey(resolveInlineMediaRemoteUrlIdentity(href)));
        if (!preservedCard) {
            continue;
        }
        applyInlineMediaCardIdentity(preservedCard, {
            tokenType: null,
            tokenTarget: '',
            tokenLabel: null,
            tokenRaw: null,
            remoteUrl: href
        });
        replaceNodeWithPreservedInlineMediaCard(anchor, preservedCard);
    }
};

const restoreInlineMediaCardsFromPreservation = (container: HTMLElement, preservation: InlineMediaCardPreservation): void => {
    if (preservation.cardsByIdentity.size <= 0) {
        return;
    }
    replaceRenderedInlineMediaCards(container, (identity) => consumePreservedInlineMediaCardByIdentity(preservation, identity));
    restoreInlineMediaTokens(container, preservation);
    replacePreservedInlineMediaRemoteAnchors(container, (identityKey) => consumePreservedInlineMediaCard(preservation, identityKey));
};

const cloneInlineMediaCardsIntoPreservedPositions = (container: HTMLElement, preservation: InlineMediaCardPreservation, retainedRoot?: HTMLElement): ReadonlyMap<HTMLElement, HTMLElement> => {
    const retainedCards = new Map<HTMLElement, HTMLElement>();
    if (preservation.cardsByIdentity.size === 0) return retainedCards;
    const clonedPreservation = cloneInlineMediaCardPreservation(preservation, retainedRoot);
    const cloneCard = (card: HTMLElement | null): HTMLElement | null => {
        if (card === null) return null;
        const clone = cloneInlineMediaCard(card);
        if (retainedRoot?.contains(card)) retainedCards.set(card, clone);
        return clone;
    };
    const resolveCard = (identity: InlineMediaCardIdentity): HTMLElement | null => cloneCard(consumePreservedInlineMediaCardByIdentity(clonedPreservation, identity));
    replaceRenderedInlineMediaCards(container, resolveCard);
    replaceInlineMediaTokensWithRenderer(container, {
        includeStreamingTail: false,
        maxTokens: null,
        requireConnectedNodes: false,
        renderToken: (_doc, token) => resolveCard(resolveInlineMediaTokenIdentity(token))
    });
    replacePreservedInlineMediaRemoteAnchors(container, (identityKey) => cloneCard(consumePreservedInlineMediaCard(clonedPreservation, identityKey)));
    return retainedCards;
};

export { cloneInlineMediaCardsIntoPreservedPositions, collectInlineMediaCardPreservation, discardInlineMediaCardsFromPreservation, restoreInlineMediaCardsFromPreservation };
export type { InlineMediaCardPreservation };
