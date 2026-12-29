/* SoAI - Settings feature MCP render resources tools prompts sections [frontend/assets/ts/features/settings/mcp/renderResourcesToolsPromptsSections.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { renderSettingsRecordList } from '@core/settings/settingsMarkup.ts';
import { sanitizeSvgDataUriToHtml } from '@core/svgSanitizer.ts';
import { isString } from '@core/typeGuards.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import { renderEmptyState } from '@core/ui/emptyState.ts';
import type { McpManagerHost } from '@features/settings/mcp/mcpManagerTypes.ts';
import type { McpSectionExpansionResolver } from '@features/settings/mcp/mcpSectionExpansionState.ts';
import { renderMcpCollapsibleSection } from '@features/settings/mcp/renderCollapsibleSection.ts';

const resolveCatalogIconHtml = (iconEntries: readonly JsonObject[]): string => {
    const src = iconEntries[0]?.['src'];
    if (!isString(src) || !src.trim()) {
        return '';
    }
    const svgHtml = sanitizeSvgDataUriToHtml(src.trim(), { className: 'mcp-catalog-icon', ariaHidden: true });
    return `<span class="mcp-catalog-icon-wrap">${svgHtml}</span>`;
};

type CatalogType = 'tools' | 'resources' | 'prompts';

const catalogLabels = (type: CatalogType): { title: string; description: string; empty: string; typeBadge: string } => {
    switch (type) {
        case 'tools':
            return { title: i18n.t('settings.mcp.tools.title'), description: i18n.t('settings.mcp.tools.description'), empty: i18n.t('settings.mcp.tools.empty'), typeBadge: i18n.t('settings.mcp.catalog.tool') };
        case 'resources':
            return { title: i18n.t('settings.mcp.resources.title'), description: i18n.t('settings.mcp.resources.description'), empty: i18n.t('settings.mcp.resources.empty'), typeBadge: i18n.t('settings.mcp.catalog.resource') };
        case 'prompts':
            return { title: i18n.t('settings.mcp.prompts.title'), description: i18n.t('settings.mcp.prompts.description'), empty: i18n.t('settings.mcp.prompts.empty'), typeBadge: i18n.t('settings.mcp.catalog.prompt') };
    }
};

const renderMcpCatalogSubgroup = (page: McpManagerHost, type: CatalogType, resolveExpanded: McpSectionExpansionResolver): string => {
    const data = page.data.getMcpData();
    const sanitizer = page.services.pageContext.sanitizer;
    const { typeBadge, title, description, empty } = catalogLabels(type);
    const server = i18n.t('settings.mcp.catalog.server');
    const unknownServer = i18n.t('settings.mcp.catalog.unknownServer');
    const noDescription = i18n.t('settings.mcp.catalog.noDescription');
    const items = data[type].map((entry) => {
        const { name, details } = 'uri' in entry ? { name: entry.uri, details: entry.name ?? entry.description } : { name: entry.name, details: entry.description };
        const descriptionText = details ? sanitizer.html(details) : noDescription;
        const serverLabel = entry.serverName ? sanitizer.html(entry.serverName) : unknownServer;
        const iconHtml = resolveCatalogIconHtml(entry.icons);
        return `<div class="settings-record-item mcp-catalog-entry">${iconHtml}<div class="settings-record-info mcp-catalog-info"><div class="settings-record-header mcp-catalog-header"><span class="settings-record-label mcp-catalog-name">${sanitizer.html(name)}</span><span class="settings-record-badge settings-record-badge--neutral mcp-catalog-type-badge">${typeBadge}</span></div><div class="settings-record-meta mcp-catalog-meta"><span class="mcp-catalog-description">${descriptionText}</span><span class="mcp-catalog-server">${server}: ${serverLabel}</span></div></div></div>`;
    });
    return renderMcpCollapsibleSection({
        id: type,
        title: type === 'tools' ? `${sanitizer.html(title)} <span class="settings-record-badge settings-record-badge--neutral section-count-badge">${items.length}</span>` : title,
        description: type === 'tools' ? sanitizer.html(description) : description,
        className: `settings-section--mcp settings-section--mcp-${type}`,
        content: renderSettingsRecordList({
            items,
            empty: renderEmptyState({ title: empty, className: 'ui-empty-state--simple' }).html,
            className: type === 'tools' ? 'settings-record-list--tools' : ''
        }),
        expanded: type !== 'tools' && items.length > 0,
        resolveExpanded
    });
};

export { renderMcpCatalogSubgroup };
