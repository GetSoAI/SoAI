/* SoAI - Shared routing collection view builders [frontend/assets/ts/core/routing/pages/collections/collectionViewBuilders.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isArray } from '@core/typeGuards.ts';
import type { HeaderActionDefinition, HeaderStatDefinition, IconDefinition } from '@core/routing/pages/pagetypes/public.ts';
import type { AriaProps, ButtonConfig, LayoutNodeValue, MarkupContent } from '@core/uiprimitives/types.ts';

interface CardGridHeaderOptions {
    title: string;
    description?: string;
    actions?: HeaderActionDefinition[];
    stats?: HeaderStatDefinition[];
    containerClass?: string;
    floating?: boolean;
}

interface CardGridHeader {
    title: string;
    description?: string;
    floating: boolean;
    actions: HeaderActionDefinition[];
    stats: HeaderStatDefinition[];
    contentLayout: 'card-grid';
    containerClass?: string;
}

interface CollectionSectionOptions {
    id: string;
    className: string;
    role?: string;
    tag?: string;
    aria?: AriaProps;
}

interface CollectionSection {
    type: string;
    tag: string;
    id: string;
    className: string;
    role: string;
    aria?: AriaProps;
    children?: LayoutNodeValue;
}

type EmptyStateIcon = IconDefinition;

interface EmptyStateOptions {
    id: string;
    className: string;
    title: string;
    description?: string;
    icon?: EmptyStateIcon;
    body?: MarkupContent;
    actions?: ButtonConfig[];
}

interface EmptyState {
    type: string;
    id: string;
    className: string;
    hidden: boolean;
    title: string;
    description?: string;
    icon?: EmptyStateIcon;
    body?: MarkupContent;
    actions?: ButtonConfig[];
}

interface CollectionSectionsOptions {
    gridId: string;
    gridClassName: string;
    emptyStates?: EmptyState[];
}

const buildCardGridHeader = ({ title, description, actions = [], stats = [], containerClass, floating = true }: CardGridHeaderOptions): CardGridHeader => {
    const header: CardGridHeader = {
        title,
        floating,
        actions,
        stats,
        contentLayout: 'card-grid'
    };
    if (description !== undefined) header.description = description;
    if (containerClass) header.containerClass = containerClass;
    return header;
};

const buildCollectionSection = ({ id, className, role = 'list', tag = 'div', aria }: CollectionSectionOptions): CollectionSection => ({
    type: 'section',
    tag,
    id,
    className,
    role,
    ...(aria ? { aria } : {})
});

const buildEmptyState = ({ id, className, title, description, icon, body, actions }: EmptyStateOptions): EmptyState => {
    const emptyState: EmptyState = {
        type: 'empty-state',
        id,
        className: `${className} ui-empty-state-region ui-collection-list__empty-state`,
        hidden: true,
        title,
        ...(icon ? { icon } : {})
    };
    if (description !== undefined) emptyState.description = description;
    if (body !== undefined) emptyState.body = body;
    if (actions !== undefined) emptyState.actions = actions;
    return emptyState;
};

const buildCollectionSections = ({ gridId, gridClassName, emptyStates = [] }: CollectionSectionsOptions): (CollectionSection | EmptyState)[] => {
    const sections: (CollectionSection | EmptyState)[] = [buildCollectionSection({ id: gridId, className: gridClassName })];
    if (isArray(emptyStates) && emptyStates.length) sections.push(...emptyStates);
    return sections;
};

export { buildCardGridHeader, buildCollectionSection, buildCollectionSections, buildEmptyState };
export type { CardGridHeaderOptions, CardGridHeader, CollectionSectionOptions, CollectionSection, EmptyStateOptions, EmptyState, CollectionSectionsOptions };
