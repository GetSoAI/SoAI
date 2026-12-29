/* SoAI - Bounded Settings record windows [frontend/assets/ts/pages/settings/controllers/usersmanager/recordWindowController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { BoundedCollectionRenderer, type CollectionViewportAnchor } from '@core/data/boundedcollectionrenderer/public.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { i18n } from '@core/i18n/index.ts';
import type { TrustedHtml } from '@core/security/public.ts';

interface RecordSnapshot<RecordType> {
    ids: readonly string[];
    lookup: ReadonlyMap<string, RecordType>;
}

const indexRecords = <RecordType>(records: readonly RecordType[], identify: (record: RecordType) => string): RecordSnapshot<RecordType> => {
    const lookup = new Map<string, RecordType>();
    for (const record of records) {
        const identifier = identify(record);
        if (!identifier || identifier.trim() !== identifier || lookup.has(identifier)) throw new Error('Invalid or duplicate Settings record identifier');
        lookup.set(identifier, record);
    }
    return { ids: Array.from(lookup.keys()), lookup };
};

interface Presentation<RecordType> extends RecordSnapshot<RecordType> {
    render: (item: RecordType) => TrustedHtml;
    query: string;
    locale: string;
    policy: string;
}

const samePresentation = <RecordType>(previous: Presentation<RecordType> | null, next: Presentation<RecordType>): boolean => previous !== null && next.ids === previous.ids && next.lookup === previous.lookup && next.query === previous.query && next.locale === previous.locale && next.policy === previous.policy;

class RecordWindow<RecordType> {
    readonly #body: HTMLElement;
    readonly #renderer: BoundedCollectionRenderer<RecordType>;
    readonly #equal: (left: RecordType, right: RecordType) => boolean;
    #submitted: Presentation<RecordType> | null = null;
    #committed: Presentation<RecordType> | null = null;
    #anchor: CollectionViewportAnchor | null = null;
    #mounted: readonly HTMLElement[] = [];

    constructor(list: HTMLElement, attribute: string, equal: (left: RecordType, right: RecordType) => boolean, onError: (error: Error) => void) {
        const body = dom.resolve('.settings-record-rows', list);
        if (!(body instanceof HTMLElement)) throw new Error('Missing Settings records container');
        this.#body = body;
        this.#equal = equal;
        body.setAttribute('data-presence-atomic', '');
        this.#renderer = new BoundedCollectionRenderer<RecordType>({
            resolveContainer: () => body,
            renderItem: (item, { id }) => {
                const presentation = this.#submitted;
                if (!presentation || presentation.lookup.get(id) !== item) throw new Error('Inconsistent Settings record');
                return requireSingleRootElement({ documentRef: body.ownerDocument, html: presentation.render(item), context: body });
            },
            resolveItemIdentifier: (element) => element.getAttribute(attribute),
            loadingLabel: () => i18n.t('common.loading'),
            patchMountedItems: true,
            onCommit: (context) => {
                this.#mounted = context.mountedElements;
                this.#committed = this.#submitted;
                this.#anchor = null;
            },
            onError: (error) => {
                this.#submitted = this.#committed;
                onError(error);
            }
        });
    }

    cancelBuild(): void {
        if (this.#submitted) {
            this.#renderer.suspendSurface();
            this.#submitted = null;
        }
    }

    present(next: Presentation<RecordType>, active: boolean): void {
        if ((!active && !next.query) || (!this.#submitted && !next.ids.length)) {
            if (this.#submitted || this.#body.childElementCount) {
                this.#anchor = this.#committed?.query ? null : this.#renderer.captureViewportAnchor();
                this.#renderer.suspendSurface();
                this.#body.replaceChildren();
                this.#submitted = null;
            }
            if (!samePresentation(this.#committed, next)) {
                this.#mounted = [];
                this.#committed = null;
            }
            return;
        }
        const previous = this.#committed;
        if (samePresentation(this.#submitted, next)) return;
        if (!this.#body.childElementCount && samePresentation(previous, next)) this.#body.append(...this.#mounted);
        const dirtyIds: string[] = [];
        for (const element of this.#mounted) {
            const identifier = element.dataset['collectionId'];
            if (!identifier) throw new Error('Missing mounted Settings identifier');
            const before = previous?.lookup.get(identifier);
            const after = next.lookup.get(identifier);
            if (after && (!before || previous?.locale !== next.locale || previous.policy !== next.policy || !this.#equal(before, after))) dirtyIds.push(identifier);
        }
        const changedQuery = previous?.query !== next.query;
        const reordered = previous !== null && (previous.ids.length !== next.ids.length || previous.ids.some((identifier, index) => identifier !== next.ids[index]));
        this.#submitted = next;
        this.#renderer.update({ ids: next.ids, lookup: next.lookup, dirtyIds, resetScroll: changedQuery && (!this.#anchor || !!next.query), restoreViewportAnchor: next.query ? undefined : (this.#anchor ?? undefined), animateLayout: !changedQuery && reordered });
    }

    dispose(): void {
        this.#renderer.dispose();
        this.#body.replaceChildren();
        this.#mounted = [];
        this.#committed = null;
        this.#submitted = null;
    }
}

export { RecordWindow, indexRecords };
export type { RecordSnapshot };
