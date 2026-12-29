/* SoAI - Shared routing panel layout controller [frontend/assets/ts/core/routing/pages/movablesections/panelLayoutController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PageDom } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { PageResources } from '@core/routing/pages/basepagecore/PageResources.ts';
import type { PageLayout } from '@core/routing/pages/basepagelayout/PageLayout.ts';
import type { PageUi } from '@core/routing/pages/basepagecore/PageUi.ts';
import { normalizeStringArray } from '@core/storage/normalization.ts';
import { isJsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { MovableLayoutEditController } from '@core/routing/pages/movablesections/layoutEditController.ts';
import { MovableSectionLayout } from '@core/routing/pages/movablesections/service.ts';
import type { MovableSectionBlueprint, MovableSectionId, MovableSectionLayoutConfig, MovableSectionLayoutHost, MovableSectionLayoutStorage } from '@core/routing/pages/movablesections/types.ts';
import type { TrustedHtml } from '@core/security/public.ts';

interface MovablePanelBlueprint extends MovableSectionBlueprint {
    rootId: string;
    className: string;
    content: TrustedHtml;
}

interface MovablePanelLayoutHost extends MovableSectionLayoutHost {
    replaceElementContent(target: Element, content: TrustedHtml | DocumentFragment, options?: { escape?: boolean }): void;
    flushDOMUpdates(): void;
}

interface MovablePanelLayoutControllerDependencies<TPanelId extends MovableSectionId> {
    readonly owner: PresentationOwner;
    host: MovablePanelLayoutHost;
    storage: MovableSectionLayoutStorage;
    config: MovableSectionLayoutConfig<TPanelId>;
    contextId: string;
    isCustomizationDisabled: () => boolean;
}

class MovablePanelLayoutController<TPanelId extends MovableSectionId, TBlueprint extends MovablePanelBlueprint> {
    readonly #host: MovablePanelLayoutHost;
    readonly #layout: MovableSectionLayout<TPanelId>;
    readonly #editController: MovableLayoutEditController<TPanelId>;
    #blueprints: Map<TPanelId, TBlueprint> = new Map();

    constructor(dependencies: MovablePanelLayoutControllerDependencies<TPanelId>) {
        this.#host = dependencies.host;
        this.#layout = new MovableSectionLayout({
            owner: dependencies.owner,
            host: dependencies.host,
            storage: dependencies.storage,
            config: dependencies.config
        });
        this.#editController = new MovableLayoutEditController({
            owner: dependencies.owner,
            layout: this.#layout,
            contextId: dependencies.contextId,
            isCustomizationDisabled: dependencies.isCustomizationDisabled
        });
    }

    load(blueprints: ReadonlyMap<TPanelId, TBlueprint>): void {
        this.#blueprints = new Map(blueprints);
        this.#layout.load(this.#blueprints);
        this.#layout.initialize();
        this.#editController.initialize();
        this.#renderSections();
    }

    hasPanel(panelId: TPanelId): boolean {
        return this.#blueprints.has(panelId);
    }

    onResponsiveLayout(): void {
        this.#layout.updateResponsiveLayout();
        this.#editController.sync();
    }

    destroy(): void {
        this.#editController.destroy();
        this.#layout.destroy();
        this.#blueprints.clear();
    }

    #renderSections(): void {
        const grid = this.#host.requireHTMLElement(this.#layout.config.gridSelector);
        const renderedSections = this.#layout.renderSections();
        this.#host.replaceElementContent(grid, renderedSections.fragment, { escape: false });
        for (const rendered of renderedSections.rendered) {
            this.#hydrateSection(rendered.id, rendered.section);
        }
        this.#host.flushDOMUpdates();
        this.#layout.applyInitialLayout();
    }

    #hydrateSection(sectionId: TPanelId, section: HTMLElement): void {
        const blueprint = this.#blueprints.get(sectionId);
        if (!blueprint) {
            throw new Error(`Movable panel blueprint missing for ${sectionId}`);
        }
        section.id = blueprint.rootId;
        this.#addClassNames(section, blueprint.className);
        const content = this.#host.requireHTMLElement('.section-content', section);
        this.#host.replaceElementContent(content, blueprint.content, { escape: false });
    }

    #addClassNames(element: HTMLElement, classNames: string): void {
        for (const className of classNames.split(' ')) {
            if (className) {
                element.classList.add(className);
            }
        }
    }
}

interface RoutedMovablePanelOwners {
    pageDom: Pick<PageDom, 'optional' | 'optionalHTMLElement' | 'requireHTMLElement' | 'replaceContent' | 'flush' | 'updateStyle' | 'updateStyles'>;
    pageResources: Pick<PageResources, 'on' | 'setTimer' | 'clearTimer'>;
    layout: Pick<PageLayout, 'applyGridPosition'>;
    pageElements: Pick<PageUi, 'createSection'>;
}

const createRoutedMovablePanelHost = (owners: RoutedMovablePanelOwners, logger: MovablePanelLayoutHost['logger']): MovablePanelLayoutHost => ({
    logger,
    optionalUI: (selector, context) => owners.pageDom.optional(selector, context ?? undefined),
    optionalHTMLElement: (selector, context) => owners.pageDom.optionalHTMLElement(selector, context ?? undefined),
    requireHTMLElement: (selector, context) => owners.pageDom.requireHTMLElement(selector, context ?? undefined),
    replaceElementContent: (target, content, options) => owners.pageDom.replaceContent(target, content, options),
    flushDOMUpdates: () => owners.pageDom.flush(),
    on: (target, event, handler, options) => owners.pageResources.on(target, event, handler, options),
    setTimer: (callback, delayMs) => owners.pageResources.setTimer(callback, delayMs),
    clearTimer: (timerId) => owners.pageResources.clearTimer(timerId),
    updateStyle: (element, property, value) => owners.pageDom.updateStyle(element, property, value),
    updateStyles: (element, styles) => owners.pageDom.updateStyles(element, styles),
    applyGridPosition: (element, position) => owners.layout.applyGridPosition(element, position),
    createSection: (id, options) => owners.pageElements.createSection(id, options)
});

const MOVABLE_PANEL_HIDDEN_KEY = 'hidden';

const createStoredMovablePanelLayout = (storage: { get(key: string, defaultValue: JsonValue): JsonValue | undefined; set(key: string, value: JsonValue): void }, key: string): MovableSectionLayoutStorage => {
    const read = (): { layout: JsonValue | null; hiddenSectionIds: string[] } => {
        const layout = storage.get(key, null) ?? null;
        return { layout, hiddenSectionIds: isJsonObject(layout) ? normalizeStringArray(layout[MOVABLE_PANEL_HIDDEN_KEY], Number.POSITIVE_INFINITY) : [] };
    };
    return {
        read,
        save: (change): void => {
            const current = read();
            const layout = change.layout ?? (isJsonObject(current.layout) ? current.layout : {});
            storage.set(key, { ...layout, [MOVABLE_PANEL_HIDDEN_KEY]: [...(change.hiddenSectionIds ?? current.hiddenSectionIds)] });
        }
    };
};

export { createRoutedMovablePanelHost, createStoredMovablePanelLayout, MovablePanelLayoutController };
export type { MovablePanelBlueprint, MovablePanelLayoutControllerDependencies, MovablePanelLayoutHost };
