/* SoAI - Shared routing movable layout pane visibility menu [frontend/assets/ts/core/routing/pages/movablesections/paneMenu.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { removeWithPresence } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { createHeaderActionController, type HeaderActionController } from '@core/headerActionBus.ts';
import { HEADER_ACTION_IDS } from '@core/headeractions/constants.ts';
import { i18n } from '@core/i18n/index.ts';
import { HeaderDropdownController } from '@core/layout/header/dropdownController.ts';
import { focusFirstPageActionsControl } from '@core/pageActionsMenuInteraction.ts';
import type { MovableSectionLayout } from '@core/routing/pages/movablesections/service.ts';
import type { MovableSectionId } from '@core/routing/pages/movablesections/types.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { createIconSlot } from '@core/ui/icons/view.ts';

const PANE_MENU_PRIORITY = 100;
const PANE_ROW_ATTRIBUTE = 'data-movable-pane-id';

interface MovablePaneMenuDependencies<TSectionId extends MovableSectionId> {
    readonly owner: PresentationOwner;
    layout: MovableSectionLayout<TSectionId>;
    contextId: string;
    isAllowed: () => boolean;
    onOpenChange: (open: boolean) => void;
}

class MovablePaneMenu<TSectionId extends MovableSectionId> {
    readonly #layout: MovableSectionLayout<TSectionId>;
    readonly #isAllowed: () => boolean;
    readonly #action: HeaderActionController;
    readonly #dropdown: HeaderDropdownController;
    readonly #rows = new Map<TSectionId, HTMLButtonElement>();
    #menu: HTMLElement | null = null;
    #button: HTMLElement | null = null;

    constructor(dependencies: MovablePaneMenuDependencies<TSectionId>) {
        this.#layout = dependencies.layout;
        this.#isAllowed = dependencies.isAllowed;
        this.#action = createHeaderActionController({ actionId: HEADER_ACTION_IDS.layoutPanes, owner: dependencies.owner, contextId: dependencies.contextId });
        this.#dropdown = new HeaderDropdownController({ host: { on: (target, event, handler) => this.#layout.host.on(target, event, handler) }, dropdownId: HEADER_ACTION_IDS.layoutPanes, onOpenChange: dependencies.onOpenChange });
    }

    setVisible(visible: boolean): void {
        if (visible) {
            this.#action.show({ priority: PANE_MENU_PRIORITY, onClick: this.#toggle });
            return;
        }
        this.#dropdown.hide();
        this.#action.hide();
    }

    isOpen(): boolean {
        return this.#dropdown.isOpen();
    }

    contains(target: EventTarget | null): boolean {
        return target instanceof Node && this.#menu?.contains(target) === true;
    }

    sync(): void {
        for (const [id, row] of this.#rows) {
            const title = this.#layout.config.resolveTitle(id);
            const text = dom.resolve('[data-button-text]', row);
            if (text && text.textContent !== title) text.textContent = title;
            const visible = this.#layout.isSectionVisible(id);
            const locked = visible ? !this.#layout.canHideSection(id) : false;
            dom.setAttribute(row, 'aria-checked', String(visible));
            dom.setAttribute(row, 'aria-disabled', String(locked));
        }
    }

    dispose(): void {
        this.#dropdown.reset();
        this.#action.dispose();
        const menu = this.#menu;
        this.#menu = null;
        this.#button = null;
        this.#rows.clear();
        if (menu?.isConnected) removeWithPresence(menu);
    }

    readonly #toggle = (event: Event): void => {
        const button = event.currentTarget;
        if (!(button instanceof HTMLElement) || !this.#isAllowed()) return;
        const menu = this.#ensureMenu();
        if (!menu) return;
        if (this.#button !== button) {
            this.#button = button;
            dom.setAttribute(button, 'aria-haspopup', 'menu');
            this.#dropdown.attach(button, menu);
        }
        if (this.#dropdown.isOpen()) {
            this.#dropdown.hide();
            return;
        }
        this.sync();
        this.#dropdown.show();
        if (this.#dropdown.isOpen()) focusFirstPageActionsControl(menu);
    };

    #ensureMenu(): HTMLElement | null {
        if (this.#menu) return this.#menu;
        const grid = this.#layout.gridElement;
        if (!grid) return null;
        const documentRef = grid.ownerDocument;
        const menu = documentRef.createElement('div');
        menu.className = 'soai-dropdown-menu command-menu u-hidden';
        menu.setAttribute('role', 'menu');
        menu.setAttribute('aria-label', i18n.t('header.actions.layoutSections'));
        for (const id of this.#layout.getSectionIds()) {
            const row = documentRef.createElement('button');
            row.type = 'button';
            row.className = 'command-menu__item';
            row.setAttribute('role', 'menuitemcheckbox');
            row.setAttribute(PANE_ROW_ATTRIBUTE, id);
            const text = documentRef.createElement('span');
            text.dataset['buttonText'] = '';
            row.append(text, createIconSlot(documentRef, getIconSync('check', { size: 16 }), { className: 'ui-icon command-menu__check' }));
            this.#rows.set(id, row);
            menu.append(row);
        }
        this.#layout.host.on(menu, 'click', this.#handleRowClick);
        grid.after(menu);
        this.#menu = menu;
        return menu;
    }

    readonly #handleRowClick = (event: Event): void => {
        const row = event.target instanceof Element ? event.target.closest(`[${PANE_ROW_ATTRIBUTE}]`) : null;
        const id = row?.getAttribute(PANE_ROW_ATTRIBUTE) ?? null;
        if (id === null || !this.#layout.config.isSectionId(id) || row?.getAttribute('aria-disabled') === 'true' || !this.#isAllowed() || this.#layout.dragState) return;
        if (this.#layout.isSectionVisible(id)) this.#layout.hideSection(id);
        else this.#layout.showSection(id);
        this.sync();
    };
}

export { MovablePaneMenu };
