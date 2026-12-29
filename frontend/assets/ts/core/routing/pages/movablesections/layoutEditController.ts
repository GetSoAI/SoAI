/* SoAI - Shared routing layout edit controller [frontend/assets/ts/core/routing/pages/movablesections/layoutEditController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getDocument, getWindow } from '@core/environment/public.ts';
import { createHeaderEditController, type HeaderEditController } from '@core/headeredit/controller.ts';
import { isScrollbarPointerPress } from '@core/layout/elementGeometry.ts';
import { isPresentationOwnerActive, isPresentationOwnerFocused, isPresentationOwnerMutationAllowed } from '@core/presentationOwner.ts';
import { MovablePaneMenu } from '@core/routing/pages/movablesections/paneMenu.ts';
import { MOVABLE_LAYOUT_HIDE_SELECTOR } from '@core/routing/pages/movablesections/sectionVisibility.ts';
import type { MovableSectionLayout } from '@core/routing/pages/movablesections/service.ts';
import type { MovableSectionId } from '@core/routing/pages/movablesections/types.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { CHANGED_EVENTS } from '@core/storage/service/constants.ts';

const MOVABLE_LAYOUT_IDLE_EXIT_MS = 10_000;

type MovableLayoutEditSource = 'button' | 'long-press';

interface MovableLayoutEditControllerDependencies<TSectionId extends MovableSectionId> {
    readonly owner: PresentationOwner;
    layout: MovableSectionLayout<TSectionId>;
    contextId: string;
    isCustomizationDisabled: () => boolean;
}

class MovableLayoutEditController<TSectionId extends MovableSectionId> {
    readonly #owner: PresentationOwner;
    readonly #layout: MovableSectionLayout<TSectionId>;
    readonly #contextId: string;
    readonly #isCustomizationDisabled: () => boolean;
    #edit: HeaderEditController | null = null;
    #menu: MovablePaneMenu<TSectionId> | null = null;
    #editing = false;
    #idleExit = false;
    #idleTimer: number | null = null;
    #pageDisposers: Array<() => void> = [];
    #editDisposers: Array<() => void> = [];

    constructor(dependencies: MovableLayoutEditControllerDependencies<TSectionId>) {
        this.#owner = dependencies.owner;
        this.#layout = dependencies.layout;
        this.#contextId = dependencies.contextId;
        this.#isCustomizationDisabled = dependencies.isCustomizationDisabled;
    }

    initialize(): void {
        if (this.#edit) {
            this.sync();
            return;
        }
        this.#menu = new MovablePaneMenu({ owner: this.#owner, layout: this.#layout, contextId: this.#contextId, isAllowed: (): boolean => this.#isEditAllowed(), onOpenChange: (): void => this.#restartIdleTimer() });
        this.#edit = createHeaderEditController({
            owner: this.#owner,
            contextId: this.#contextId,
            isAllowed: (): boolean => this.#isEditAllowed(),
            isEditing: (): boolean => this.#editing,
            setEditing: (editing: boolean): void => (editing ? this.#enter('button') : this.#exit())
        });
        this.#layout.setLongPressHandler({
            isAvailable: (): boolean => this.#isEditAllowed(),
            enter: (): boolean => {
                if (!this.#editing) this.#enter('long-press');
                return this.#editing;
            }
        });
        this.#pageDisposers.push(this.#layout.host.on(getWindow(), CHANGED_EVENTS.dashboardCustomization, (): void => this.#handleStorageChange()));
        this.sync();
    }

    sync(): void {
        if (!this.#edit) return;
        if (this.#editing && !this.#isEditAllowed()) this.#exit();
        this.#edit.sync();
    }

    destroy(): void {
        this.#exit();
        this.#layout.setLongPressHandler(null);
        for (const dispose of this.#pageDisposers.splice(0)) dispose();
        this.#menu?.dispose();
        this.#edit?.dispose();
        this.#menu = null;
        this.#edit = null;
    }

    #enter(source: MovableLayoutEditSource): void {
        if (this.#editing || !this.#isEditAllowed() || !this.#isPresented()) return;
        this.#layout.reloadFromStorage();
        this.#editing = true;
        this.#idleExit = source === 'long-press';
        this.#menu?.setVisible(true);
        this.#edit?.sync();
        this.#layout.setEditing(true);
        this.#bindEditListeners();
        this.#restartIdleTimer();
    }

    #exit(): void {
        if (!this.#editing) return;
        this.#editing = false;
        this.#idleExit = false;
        this.#layout.host.clearTimer(this.#idleTimer);
        this.#idleTimer = null;
        for (const dispose of this.#editDisposers.splice(0)) dispose();
        this.#menu?.setVisible(false);
        this.#edit?.sync();
        this.#layout.setEditing(false);
    }

    #bindEditListeners(): void {
        const host = this.#layout.host;
        const documentRef = getDocument();
        const surface = host.requireHTMLElement('.page-scrollable');
        this.#editDisposers.push(
            host.on(getWindow(), 'pointerdown', this.#handlePointerDown, { capture: true }),
            host.on(surface, 'click', this.#handleSurfaceClick, { capture: true }),
            host.on(documentRef, 'keydown', this.#handleKeyDown),
            host.on(documentRef, 'visibilitychange', (): void => {
                if (documentRef.visibilityState === 'hidden') this.#exit();
            })
        );
        if (this.#owner.type !== 'global') {
            this.#editDisposers.push(
                this.#owner.presentation.subscribe((): void => {
                    if (!this.#isPresented()) this.#exit();
                })
            );
        }
    }

    readonly #handlePointerDown = (event: Event): void => {
        this.#layout.suppressNextClick = this.#menu?.isOpen() === true || (event instanceof PointerEvent && isScrollbarPointerPress(event));
        this.#restartIdleTimer();
    };

    readonly #handleSurfaceClick = (event: Event): void => {
        if (this.#menu?.contains(event.target)) return;
        event.preventDefault();
        event.stopPropagation();
        const hideButton = event.target instanceof Element ? event.target.closest(MOVABLE_LAYOUT_HIDE_SELECTOR) : null;
        const sectionId = hideButton?.closest(`[${this.#layout.config.sectionIdAttribute}]`)?.getAttribute(this.#layout.config.sectionIdAttribute) ?? null;
        if (sectionId !== null && this.#layout.config.isSectionId(sectionId)) {
            if (this.#isEditAllowed()) this.#layout.hideSection(sectionId);
            else this.sync();
            this.#menu?.sync();
            return;
        }
        if (this.#layout.suppressNextClick) {
            this.#layout.suppressNextClick = false;
            return;
        }
        this.#exit();
    };

    readonly #handleKeyDown = (event: Event): void => {
        if (!(event instanceof KeyboardEvent) || event.defaultPrevented || this.#menu?.isOpen()) return;
        if (event.key !== 'Escape') {
            this.#restartIdleTimer();
            return;
        }
        event.preventDefault();
        if (this.#layout.dragState) this.#layout.cancelDrag();
        else this.#exit();
    };

    #handleStorageChange(): void {
        if (this.#editing) {
            this.sync();
            return;
        }
        this.#layout.reloadFromStorage();
        this.#edit?.sync();
    }

    #restartIdleTimer(): void {
        if (!this.#editing || !this.#idleExit) return;
        this.#layout.host.clearTimer(this.#idleTimer);
        this.#idleTimer = this.#layout.host.setTimer((): void => {
            this.#idleTimer = null;
            if (this.#layout.dragState || this.#menu?.isOpen()) this.#restartIdleTimer();
            else this.#exit();
        }, MOVABLE_LAYOUT_IDLE_EXIT_MS);
    }

    #isPresented(): boolean {
        return this.#owner.type === 'global' || (this.#owner.presentation.isVisible() && isPresentationOwnerFocused(this.#owner));
    }

    #isEditAllowed(): boolean {
        return !this.#isCustomizationDisabled() && isPresentationOwnerMutationAllowed(this.#owner) && isPresentationOwnerActive(this.#owner);
    }
}

export { MovableLayoutEditController };
export type { MovableLayoutEditControllerDependencies };
