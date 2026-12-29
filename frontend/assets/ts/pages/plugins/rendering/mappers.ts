/* SoAI - Plugins page rendering layer mapping [frontend/assets/ts/pages/plugins/rendering/mappers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { pluginsPageConfig } from '@core/routing/pages/collections/collectionPageConfig.ts';
import { buildCardGridHeader, buildCollectionSections, buildEmptyState } from '@core/routing/pages/collections/collectionViewBuilders.ts';
import { SOAI_WEBSITE_URL } from '@core/ui/branding/pageBranding.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { getCollectionDisplayModeOption, type CollectionDisplayMode } from '@core/uiprimitives/viewmode/collection.ts';
import { renderListTable, type ListTableColumn } from '@core/uiprimitives/listTable.ts';
import { renderSortControl } from '@core/uiprimitives/sortableList.ts';
import type { SortDirection } from '@core/ui/tables/sortableTable.ts';
import { PLUGINS_ACTION_DOWNLOAD_PLUGIN, PLUGINS_ACTION_OPEN_CONCURRENT, PLUGINS_ACTION_STOP_ALL } from '@features/plugins/public.ts';
import { PLUGINS_ACTION_SORT_LIST, PLUGINS_ACTION_TOGGLE_VIEW_MODE } from '@pages/plugins/actions.ts';
import { createPluginsSortControlDefinition, normalizePluginsSortState } from '@pages/plugins/controllers/page/listSortingController.ts';
import type { GetIconSyncFunctionValue } from '@pages/plugins/rendering/contracts.ts';

const PLUGINS_GRID = pluginsPageConfig.grid;
const PLUGIN_EMPTY_STATES = PLUGINS_GRID.emptyStateIds;

const buildPluginsHeader = (getIconSync: GetIconSyncFunctionValue, viewMode: CollectionDisplayMode, sortBy: string, sortOrder: SortDirection) => {
    const viewModeOption = getCollectionDisplayModeOption(viewMode);
    return buildCardGridHeader({
        title: i18n.t('plugins.title'),
        description: i18n.t('plugins.description'),
        actions: [
            { type: 'search', attributes: { 'data-page-actions-menu-order': 20 } },
            { type: 'custom', html: renderSortControl({ ...createPluginsSortControlDefinition(normalizePluginsSortState({ sortBy, sortOrder })), attributes: { 'data-page-actions-menu-order': 50, 'data-command-menu-group': 'view' } }) },
            {
                type: 'filter',
                filter: {
                    type: 'select',
                    id: 'plugins-provider-filter',
                    attributes: { 'data-page-actions-menu-order': 30, 'data-command-menu-group': 'view' },
                    options: [
                        { value: 'all', label: i18n.t('plugins.filters.allPlugins') },
                        { value: 'active', label: i18n.t('plugins.filters.active') },
                        { value: 'inactive', label: i18n.t('plugins.filters.inactive') }
                    ]
                }
            },
            {
                type: 'filter',
                filter: {
                    type: 'select',
                    id: 'plugins-status-filter',
                    attributes: { 'data-page-actions-menu-order': 40, 'data-command-menu-group': 'view' },
                    options: [
                        { value: 'all', label: i18n.t('plugins.filters.allTypes') },
                        { value: 'builtin', label: i18n.t('plugins.filters.builtin') },
                        { value: 'thirdparty', label: i18n.t('plugins.filters.thirdparty') }
                    ]
                }
            },
            {
                type: 'button',
                content: uiHtml`${getIconSync(viewModeOption.icon, { size: 24, strokeWidth: 1.5 })}<span>${viewModeOption.label}</span>`,
                variant: 'ui-variant-neutral',
                id: 'plugins-view-mode-toggle',
                attributes: { 'data-page-actions-menu-order': 60, 'data-command-menu-group': 'view', 'data-action': PLUGINS_ACTION_TOGGLE_VIEW_MODE, 'aria-pressed': String(viewModeOption.pressed) },
                ariaLabel: viewModeOption.label
            },
            {
                type: 'button',
                content: uiHtml`${getIconSync('add', { size: 24, strokeWidth: 1.5 })}<span>${i18n.t('plugins.actions.installPlugin')}</span>`,
                variant: 'ui-variant-accent',
                id: PLUGINS_ACTION_DOWNLOAD_PLUGIN,
                attributes: { 'data-page-actions-menu-order': 10, 'data-action': PLUGINS_ACTION_DOWNLOAD_PLUGIN },
                ariaLabel: i18n.t('plugins.actions.installPlugin')
            }
        ],
        stats: [
            { id: 'total-plugins', label: i18n.t('plugins.stats.totalPlugins.plural') },
            {
                id: 'active-plugins',
                label: i18n.t('plugins.stats.activePlugins.plural'),
                actions: [{ actionId: PLUGINS_ACTION_STOP_ALL, buttonId: PLUGINS_ACTION_STOP_ALL, label: i18n.t('plugins.actions.stopAllPlugins'), iconName: 'stop', tone: 'danger', hidden: true }]
            },
            { id: 'persistent-plugins', label: i18n.t('plugins.stats.persistentPlugins.plural') },
            {
                id: 'max-concurrent-plugins',
                label: i18n.t('plugins.stats.concurrentPlugins.plural'),
                actions: [{ actionId: PLUGINS_ACTION_OPEN_CONCURRENT, label: i18n.t('plugins.actions.configureConcurrentPlugins') }]
            },
            { id: 'last-used-plugin', label: i18n.t('plugins.stats.lastUsedPlugin') },
            {
                id: 'plugin-authoring',
                minViewportWidth: 1200,
                label: i18n.t('help.documentationUrl'),
                externalLink: {
                    value: i18n.t('plugins.stats.buildAPlugin'),
                    href: `${SOAI_WEBSITE_URL}/documentation/creating-a-new-plugin`,
                    type: 'plugins-docs-cta'
                }
            }
        ]
    });
};

const buildPluginsListColumns = (sortBy: string, sortOrder: SortDirection): readonly ListTableColumn[] => [
    { label: i18n.t('plugins.table.name'), sortKey: 'name', sortAction: PLUGINS_ACTION_SORT_LIST, active: sortBy === 'name', direction: sortBy === 'name' ? sortOrder : undefined },
    { label: i18n.t('plugins.table.details'), sortKey: 'models', sortAction: PLUGINS_ACTION_SORT_LIST, active: sortBy === 'models', direction: sortBy === 'models' ? sortOrder : undefined },
    { label: i18n.t('plugins.table.status'), sortKey: 'status', sortAction: PLUGINS_ACTION_SORT_LIST, active: sortBy === 'status', direction: sortBy === 'status' ? sortOrder : undefined },
    { label: i18n.t('common.actions.actions'), className: 'ui-collection-list__header-cell--actions' }
];

const buildPluginsSections = (sortBy: string, sortOrder: SortDirection) => {
    const sections = buildCollectionSections({
        gridId: PLUGINS_GRID.gridId,
        gridClassName: PLUGINS_GRID.gridClassName,
        emptyStates: [
            buildEmptyState({
                id: PLUGIN_EMPTY_STATES.empty,
                className: 'plugins-empty',
                icon: { name: 'search', options: { size: 48, strokeWidth: 1.5 } },
                title: i18n.t('plugins.empty.noPlugins'),
                description: i18n.t('common.search.tryDifferentKeywordsOrFilters')
            })
        ]
    });
    sections.splice(1, 0, {
        type: 'section',
        tag: 'div',
        id: 'plugins-list-surface',
        className: 'plugins-list-surface ui-collection-list',
        role: 'region',
        children: renderListTable({ tableClassName: 'plugins-list-table', bodyId: 'plugins-list-body', columns: buildPluginsListColumns(sortBy, sortOrder) })
    });
    return sections;
};

export { buildPluginsHeader, buildPluginsSections };
