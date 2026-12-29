/* SoAI - Updates page system markup builder [frontend/assets/ts/pages/updates/controllers/UpdatesSystemMarkupBuilder.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveCheckerboardClass } from '@core/dom/checkerboardAssignment.ts';
import { i18n } from '@core/i18n/index.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import { UPDATES_ACTION_OPEN_PLUGINS } from '@pages/updates/actions.ts';
import { securityApi, renderLabelAttributes, toTrustedHtml, toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { renderStatCardActions } from '@core/ui/statCardActions.ts';
import { formatDateTime } from '@core/primitives/dateTime.ts';
import { EMPTY_UI_HTML } from '@core/security/uiHtml.ts';
import type { UpdatesControllerSystemSurface } from '@pages/updates/controllers/contracts.ts';
import type { NormalizedUpdatePayload } from '@pages/updates/types.ts';

const buildVersionBlocks = (currentVersion: string, latestVersion: string, currentLabel: string, latestLabel: string, sanitizeHtml: (value: string) => string, latestAction = EMPTY_UI_HTML): string => {
    const versions = [
        { value: currentVersion, label: currentLabel, action: EMPTY_UI_HTML },
        { value: latestVersion, label: latestLabel, action: latestAction }
    ];
    const cards = versions.map(
        ({ value, label, action }, index) => `
        <div class="ui-mini-stat-strip__card ${resolveCheckerboardClass(index, { columns: 2 })}">
            ${action.html}
            <span class="ui-mini-stat-strip__value" dir="auto">${sanitizeHtml(value)}</span>
            <span class="ui-mini-stat-strip__label">${sanitizeHtml(label)}</span>
        </div>
    `
    );
    return `<div class="ui-mini-stat-strip">${cards.join('')}</div>`;
};

const buildBackendUpdatesMarkup = (plugins: readonly PluginRecord[]): TrustedHtml => {
    const unknown = i18n.t('common.unknown');
    const label = i18n.t('updates.backend.viewPlugins');
    return toTrustedUiHtml(plugins.map((plugin) => `<div class="update-summary-card surface-card"><div class="update-summary-header"><h2 class="update-summary-title" dir="auto">${securityApi.escapeHtml(plugin.displayName || plugin.name || unknown)}</h2><span class="ui-status-badge status-blue">${i18n.t('plugins.modal.manageBackend.update_available')}</span></div>${buildVersionBlocks(plugin.backendUpdate?.currentVersion || unknown, plugin.backendUpdate?.latestVersion || unknown, i18n.t('plugins.modal.manageBackend.current_version'), i18n.t('plugins.modal.manageBackend.newVersion'), securityApi.escapeHtml)}<div class="update-actions"><button class="ui-button ui-variant-primary" data-action="${UPDATES_ACTION_OPEN_PLUGINS}" type="button" ${renderLabelAttributes(label)}>${label}</button></div></div>`).join(''));
};

const buildUpdatesSummaryMarkup = (dependencies: Pick<UpdatesControllerSystemSurface, 'sanitizeHtml' | 'sanitizeUrl' | 'getIconSync'> & { update: NormalizedUpdatePayload; savedLabel?: string | undefined; unknownLabel: string; updatesAvailableLabel: string; upToDateLabel: string; sectionTitle: string; currentVersionLabel: string; latestVersionLabel: string; publishedLabel: string; releaseLinkLabel: string; installActionLabel: string; installActionAriaLabel: string }): TrustedHtml => {
    const update = dependencies.update;
    const currentVersion = update.currentVersion || dependencies.unknownLabel;
    const latestVersion = update.latestVersion || dependencies.unknownLabel;
    const badge = dependencies.savedLabel ? `<span class="ui-status-badge status-grey">${dependencies.savedLabel}</span>` : update.updateAvailable ? `<span class="ui-status-badge status-orange">${dependencies.updatesAvailableLabel}</span>` : `<span class="ui-status-badge up-to-date">${dependencies.upToDateLabel}</span>`;

    const published = formatReleaseDate(update.publishedAt);
    const metadata = published ? `<div class="update-metadata"><span class="metadata-label">${dependencies.publishedLabel}</span><span class="metadata-value">${dependencies.sanitizeHtml(published)}</span></div>` : '';
    const releaseUrl = update.releaseUrl && dependencies.sanitizeUrl(update.releaseUrl, { allowRelative: false, allowDataImage: false, allowBlob: false });
    const latestAction = renderStatCardActions({
        getIconSync: dependencies.getIconSync,
        link: releaseUrl ? { href: releaseUrl, label: dependencies.releaseLinkLabel } : undefined
    });
    const actionHtml = update.updateAvailable ? `<div class="update-actions"><button class="ui-button ui-variant-accent" id="installUpdateBtn" data-action="updates.install" type="button" aria-label="${dependencies.installActionAriaLabel}" data-tooltip="${dependencies.installActionAriaLabel}">${dependencies.installActionLabel}</button></div>` : '';

    return toTrustedUiHtml(`<div class="update-summary-card surface-card"><div class="update-summary-header"><h2 class="update-summary-title">${dependencies.sectionTitle}</h2>${badge}</div>${buildVersionBlocks(currentVersion, latestVersion, dependencies.currentVersionLabel, dependencies.latestVersionLabel, dependencies.sanitizeHtml, latestAction)}${actionHtml}${metadata}</div>`);
};

const buildUpdatesReleaseNotesMarkup = (dependencies: { update: NormalizedUpdatePayload; sanitizeHtml: (value: string) => string; renderMarkdown: (value: string) => TrustedHtml; partialLabel: string }): { html: TrustedHtml; hasNotes: boolean } => {
    const update = dependencies.update;
    const entries = update.releaseHistory.length > 0 ? update.releaseHistory : update.releaseNotes.trim() ? [{ version: update.latestVersion, body: update.releaseNotes, publishedAt: update.publishedAt }] : [];
    if (entries.length === 0 && update.releaseHistoryComplete) {
        return { html: EMPTY_UI_HTML, hasNotes: false };
    }
    const sections = entries.map((entry) => `<section class="release-notes-entry"><h4>${dependencies.sanitizeHtml(entry.version)}</h4><div class="release-notes-entry-body">${dependencies.renderMarkdown(entry.body).html}</div></section>`);
    if (!update.releaseHistoryComplete) {
        sections.push(`<p class="release-notes-partial">${dependencies.sanitizeHtml(dependencies.partialLabel)}</p>`);
    }
    return {
        html: toTrustedHtml(sections.join('')),
        hasNotes: true
    };
};

const formatReleaseDate = (value: string): string => {
    if (!value) {
        return '';
    }
    return formatDateTime(value, false);
};

export { buildBackendUpdatesMarkup, buildUpdatesReleaseNotesMarkup, buildUpdatesSummaryMarkup };
