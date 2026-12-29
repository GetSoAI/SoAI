/* SoAI - Studio page skeleton rendering [frontend/assets/ts/pages/studio/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioImageBackdrop } from '@core/api/contracts/studioPresetContracts.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { renderSearchField } from '@core/ui/searchField.ts';
import { renderSegmentedControl } from '@core/ui/controls/segmentedcontrol/view.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import { STUDIO_MODES, STUDIO_VIEWS, type StudioMode, type StudioView } from '@pages/studio/contracts/sessionDomain.ts';
import type { ComposerRecovery } from '@pages/studio/state/studioSession.ts';
import { button, iconSlot, loadingRow } from '@pages/studio/rendering/studioMarkupDomain.ts';

const VIEW_BADGES: Readonly<Record<StudioView, { readonly ref: string; readonly tone: string }>> = {
    results: { ref: 'stage-count', tone: 'status-blue' },
    history: { ref: 'history-count', tone: 'status-grey' },
    tasks: { ref: 'tasks-count', tone: 'status-orange' }
};

const viewLabel = (view: StudioView): string => (view === 'results' ? i18n.t('studio.view.results') : view === 'history' ? i18n.t('studio.view.history') : i18n.t('studio.view.tasks'));

const modeLabel = (mode: StudioMode): string => (mode === 'edit' ? i18n.t('studio.mode.edit') : mode === 'upscale' ? i18n.t('studio.mode.upscale') : i18n.t('studio.mode.create'));
const modeTooltip = (mode: StudioMode): string => (mode === 'edit' ? i18n.t('studio.mode.editTooltip') : mode === 'upscale' ? i18n.t('studio.mode.upscaleTooltip') : i18n.t('studio.mode.createTooltip'));
const modeTitle = (mode: StudioMode): string => (mode === 'edit' ? i18n.t('studio.mode.editTitle') : mode === 'upscale' ? i18n.t('studio.mode.upscaleTitle') : i18n.t('studio.mode.createTitle'));

const renderModeSwitch = (mode: StudioMode): TrustedHtml =>
    renderSegmentedControl({
        name: 'mode',
        label: i18n.t('studio.mode.label'),
        action: STUDIO_ACTIONS.mode,
        role: 'tablist',
        className: 'studio-mode-switch',
        selectedValue: mode,
        options: STUDIO_MODES.map((value) => ({ value, label: modeLabel(value), id: `studio-mode-${value}`, controls: 'studio-composer', tooltip: modeTooltip(value) }))
    });

const renderViewSwitch = (view: StudioView): TrustedHtml =>
    renderSegmentedControl({
        name: 'view',
        label: i18n.t('studio.view.label'),
        action: STUDIO_ACTIONS.view,
        role: 'tablist',
        className: 'studio-view-switch',
        selectedValue: view,
        options: STUDIO_VIEWS.map((value) => ({
            value,
            id: `studio-view-${value}`,
            controls: `studio-panel-${value}`,
            label: viewLabel(value),
            hidden: value === 'tasks' && view !== 'tasks',
            trailing: uiHtml`<span class="${uiAttr(`ui-status-badge ${VIEW_BADGES[value].tone} studio-count-badge`)}" data-studio-ref="${VIEW_BADGES[value].ref}" hidden></span>`
        }))
    });

const renderHistorySearch = (view: StudioView, query: string): TrustedHtml => {
    const placeholder = i18n.t('studio.history.searchPlaceholder');
    const search = renderSearchField({ inputId: 'studio-history-search', placeholder, attributes: uiHtml` aria-label="${uiAttr(i18n.t('studio.history.searchLabel'))}" maxlength="256" autocomplete="off" spellcheck="false" value="${uiAttr(query)}"` });
    return uiHtml`<div class="studio-history-slot studio-history-search-slot"><div class="studio-history-search-host studio-history-chrome" role="search" data-studio-ref="search-field" data-placeholder="${uiAttr(placeholder)}" data-presence-atomic ${uiAttributes({ hidden: view !== 'history' })}>${search}</div></div>`;
};

const renderConfigurationToggle = (): TrustedHtml => uiHtml`<button type="button" class="ui-icon-button configuration-toggle-btn studio-configuration-toggle" data-action="${STUDIO_ACTIONS.configuration}" data-studio-ref="configuration-toggle" aria-haspopup="dialog" aria-expanded="false" aria-description="${uiAttr(i18n.t('common.holdShortcuts.presetsHint'))}" ${renderLabelAttributes(i18n.t('studio.configuration.open'))}>${iconSlot('model-config')}</button>`;

const renderComposerRecovery = (recovery: ComposerRecovery | null): TrustedHtml => {
    if (recovery === null) return EMPTY_UI_HTML;
    const message = recovery === 'unreadable' ? i18n.t('studio.composer.recoveryUnreadable') : i18n.t('studio.composer.recoveryUnavailable');
    return uiHtml`<div class="form-disclaimer form-disclaimer-warning studio-inline-notice" data-studio-ref="composer-recovery" data-presence-atomic role="status"><span>${message}</span>${recovery === 'unreadable' ? button(i18n.t('studio.composer.recoveryStart'), { action: STUDIO_ACTIONS.recoverComposer, small: true }) : EMPTY_UI_HTML}</div>`;
};

const renderComposerPane = (mode: StudioMode, recovery: ComposerRecovery | null): TrustedHtml => uiHtml`<section class="studio-pane ui-pane-content studio-pane--composer" aria-label="${uiAttr(i18n.t('studio.composer.label'))}">
    <div class="studio-surface ui-pane-surface surface-card"><div class="studio-surface-body ui-pane-surface-body">
        <div class="card-title-bar studio-pane-section-header studio-composer-header" data-pane-page-header>${renderModeSwitch(mode)}<h2 class="visually-hidden" data-studio-ref="composer-title">${modeTitle(mode)}</h2>${button(i18n.t('translation.page.clearLabel'), { action: STUDIO_ACTIONS.clearComposer, attributes: uiAttributes({ 'data-studio-ref': 'clear-composer', 'data-pane-glide-control': true, 'data-presence': true, hidden: true, disabled: true }) })}</div>
        <div class="studio-composer-scroll" data-studio-ref="composer-scroll">
            ${renderComposerRecovery(recovery)}
            <div class="studio-composer-fields" id="studio-composer" role="tabpanel" aria-labelledby="studio-mode-${mode}" data-studio-ref="fields"></div>
        </div>
        <div class="studio-generate-bar" data-studio-ref="generate-bar" data-presence-atomic hidden>
            <div class="studio-generate-bar-content" data-studio-ref="bar"></div>
            <button type="button" class="ui-button ui-variant-ghost studio-results-jump" data-action="${STUDIO_ACTIONS.viewResults}" data-studio-ref="view-results" data-presence data-presence-atomic ${renderLabelAttributes(i18n.t('studio.composer.viewResults'))} hidden><span>${i18n.t('studio.composer.viewResults')}</span>${iconSlot('chevron-down')}</button>
            <span class="visually-hidden" id="studio-generate-reason" data-studio-ref="generate-reason"></span>
        </div>
        <div class="studio-activity-line ui-collection-card__status-line ui-collection-card__status-line--progress" data-studio-ref="activity-line" role="progressbar" aria-label="${uiAttr(i18n.t('studio.composer.working'))}" aria-valuemin="0" aria-valuemax="100" hidden></div>
    </div></div>
</section>`;

const renderResultsPane = (view: StudioView, query: string): TrustedHtml => uiHtml`<section class="studio-pane ui-pane-content studio-pane--results" aria-label="${uiAttr(i18n.t('studio.results.label'))}">
    <div class="studio-surface ui-pane-surface surface-card"><div class="studio-surface-body ui-pane-surface-body" data-scrolled="false">
        <div class="card-title-bar studio-pane-section-header studio-composer-header studio-results-header" data-pane-page-header data-studio-ref="results-header" data-view="${view}">
            <div class="studio-results-header-controls">
                ${renderViewSwitch(view)}
                ${renderHistorySearch(view, query)}
                <div class="studio-history-slot studio-history-filter-slot"><div class="page-header-filters studio-history-filters studio-history-chrome" role="group" aria-label="${uiAttr(i18n.t('studio.history.filtersLabel'))}" data-studio-ref="history-filters" data-presence-atomic ${uiAttributes({ hidden: view !== 'history' })}></div></div>
            </div>
            <div class="studio-history-tools studio-history-chrome" data-studio-ref="history-tools" data-presence-atomic ${uiAttributes({ hidden: view !== 'history' })}></div>
            ${renderConfigurationToggle()}
        </div>
        <div class="studio-results-scroll" data-studio-ref="stage-scroll">
            <section class="studio-pane-section studio-pane-section--results" id="studio-panel-results" role="tabpanel" aria-labelledby="studio-view-results" data-studio-ref="panel-results" ${uiAttributes({ hidden: view !== 'results' })}>
                <div class="studio-restore-loading" data-studio-ref="restore-loading" hidden>${loadingRow(i18n.t('common.loading'), 'studio-loading studio-loading-chip')}</div>
                <div data-studio-ref="restore-host"></div>
                <div class="studio-results-list" data-studio-ref="stage"></div>
            </section>
            <section class="studio-pane-section studio-pane-section--history" id="studio-panel-history" role="tabpanel" aria-labelledby="studio-view-history" data-studio-ref="panel-history" ${uiAttributes({ hidden: view !== 'history' })}>
                <div class="studio-history-list" role="list" aria-label="${uiAttr(i18n.t('studio.view.history'))}" data-studio-ref="history"></div>
            </section>
            <section class="studio-pane-section studio-pane-section--tasks" id="studio-panel-tasks" role="tabpanel" aria-labelledby="studio-view-tasks" data-studio-ref="panel-tasks" ${uiAttributes({ hidden: view !== 'tasks' })}>
                <div class="studio-history-list studio-tasks-list" role="list" aria-label="${uiAttr(i18n.t('studio.view.tasks'))}" data-view-mode="list" data-studio-ref="tasks"></div>
            </section>
        </div>
    </div></div>
</section>`;

const renderStudioPageView = (state: { mode: StudioMode; view: StudioView; query: string; imageBackdrop: StudioImageBackdrop; composerRecovery?: ComposerRecovery | null }): TrustedHtml => uiHtml`<div class="studio-container" data-section="studio" data-image-backdrop="${uiAttr(state.imageBackdrop)}" data-page-transition-surface="true" role="region" aria-label="${uiAttr(i18n.t('studio.title'))}">
    <div class="studio-content-wrapper">
        <div class="studio-split">${renderComposerPane(state.mode, state.composerRecovery ?? null)}${renderResultsPane(state.view, state.query)}</div>
    </div>
    <div class="page-actions studio-menu-host" data-studio-ref="job-menu"><div class="page-actions__menu" role="toolbar" aria-label="${uiAttr(i18n.t('studio.job.more'))}"></div></div>
    <div class="visually-hidden" role="status" aria-live="polite" data-studio-ref="live"></div>
</div>`;

export { modeTitle, renderStudioPageView };
