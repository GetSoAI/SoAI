/* SoAI - Shared routing rendering [frontend/assets/ts/core/routing/pages/movablesections/rendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { requireDocument } from '@core/environment/public.ts';
import { i18n } from '@core/i18n/index.ts';
import type { CreateSectionOptions, GridPosition } from '@core/routing/pages/pagetypes/public.ts';
import { EMPTY_UI_HTML } from '@core/security/uiHtml.ts';
import { renderSectionButton } from '@core/ui/sectionButton.ts';
import type { MovableSectionBlueprint, MovableSectionId, MovableSectionLayoutConfig } from '@core/routing/pages/movablesections/types.ts';
import { parseGridPosition } from '@core/routing/pages/movablesections/normalization.ts';
import { MOVABLE_LAYOUT_HIDE_CONTROL } from '@core/routing/pages/movablesections/sectionVisibility.ts';

interface MovableSectionElementState {
    locked: boolean;
    collapsed: boolean;
    hidden: boolean;
}

const appendMovableHideButton = <TSectionId extends MovableSectionId>(section: HTMLElement, sectionId: TSectionId, title: string, config: MovableSectionLayoutConfig<TSectionId>): void => {
    const header = dom.resolve(config.dragHandleSelector, section);
    if (!(header instanceof HTMLElement)) {
        throw new Error(`Movable section "${sectionId}" requires a drag handle header`);
    }
    header.append(dom.createFragment(renderSectionButton({ id: `${sectionId}-layout-hide`, control: MOVABLE_LAYOUT_HIDE_CONTROL, label: i18n.t('movableLayout.hideSection', { title }), icon: 'close', variant: 'ui-round-button--delete', hidden: true })));
};

const createMovableSectionElement = <TSectionId extends MovableSectionId>(
    sectionId: TSectionId,
    blueprint: MovableSectionBlueprint,
    position: GridPosition,
    dependencies: {
        config: MovableSectionLayoutConfig<TSectionId>;
        createSection: (id: string, options: CreateSectionOptions) => HTMLElement;
        registerDrag: (section: HTMLElement, id: TSectionId) => void;
        state: MovableSectionElementState;
    }
): HTMLElement => {
    const title = dependencies.config.resolveTitle(sectionId);
    const config: CreateSectionOptions = {
        title,
        subtitle: dependencies.config.resolveSubtitle(sectionId),
        controls: blueprint.controls ? blueprint.controls() : EMPTY_UI_HTML,
        showSubtitle: blueprint.showSubtitle,
        className: dependencies.config.sectionClassName,
        position
    };
    const section = dependencies.createSection(sectionId, config);
    if (!dependencies.config.fixedSectionIds.has(sectionId)) {
        appendMovableHideButton(section, sectionId, title, dependencies.config);
    }
    dependencies.registerDrag(section, sectionId);
    section.classList.toggle('is-locked', dependencies.state.locked);
    section.classList.toggle('is-collapsed', dependencies.state.collapsed);
    section.hidden = dependencies.state.hidden;
    return section;
};

const renderMovableSections = <TSectionId extends MovableSectionId>(
    blueprints: Map<TSectionId, MovableSectionBlueprint>,
    positions: Map<TSectionId, GridPosition>,
    config: MovableSectionLayoutConfig<TSectionId>,
    dependencies: {
        createSection: (sectionId: TSectionId, blueprint: MovableSectionBlueprint, position: GridPosition) => HTMLElement;
    }
): { fragment: DocumentFragment; rendered: Array<{ id: TSectionId; section: HTMLElement }> } => {
    const fragment = requireDocument().createDocumentFragment();
    const rendered: Array<{ id: TSectionId; section: HTMLElement }> = [];
    for (const [id, blueprint] of blueprints.entries()) {
        const defaultLayout = parseGridPosition(blueprint.layout, config.settings.columns);
        if (!defaultLayout) {
            throw new Error(`Movable layout blueprint for section "${id}" is invalid`);
        }
        const layout = positions.get(id) ?? defaultLayout;
        const section = dependencies.createSection(id, blueprint, layout);
        fragment.appendChild(section);
        rendered.push({ id, section });
    }
    return { fragment, rendered };
};

export { createMovableSectionElement, renderMovableSections };
