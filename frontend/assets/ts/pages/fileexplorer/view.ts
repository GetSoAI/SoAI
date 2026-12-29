/* SoAI - File explorer page rendering [frontend/assets/ts/pages/fileexplorer/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderFileBrowserStatusBar, renderFileBrowserTable } from '@core/fileexplorerbrowser/tableMarkup.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderLabelAttributes, toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { FILE_EXPLORER_ACTION_SELECT_ALL, FILE_EXPLORER_ACTION_SORT, FILE_EXPLORER_ACTION_TASK_PANEL_TOGGLE, FILE_EXPLORER_ACTION_UPLOAD_FILES } from '@features/fileexplorer/public.ts';
import { renderFileExplorerHeaderWidget, type FileExplorerHeaderWidgetDependencies } from '@pages/fileexplorer/rendering/FileExplorerHeaderWidget.ts';

const CONTENT_SLOT_MARKER = '<!-- Page content goes here -->';

const renderFileExplorerPageView = (dependencies: FileExplorerHeaderWidgetDependencies): TrustedHtml => {
    const { header, initialViewMode } = renderFileExplorerHeaderWidget(dependencies);

    const content = `
	        <section id="file-explorer-root" class="file-explorer-layout file-explorer-layout--tasks" data-view-mode="${initialViewMode}">
	            <section class="file-explorer-card file-explorer-table-wrap">
		                ${
                            renderFileBrowserTable({
                                rowsBodyId: 'file-explorer-rows-body',
                                sortAction: FILE_EXPLORER_ACTION_SORT,
                                sortState: dependencies.sortState,
                                loadingLabel: i18n.t('fileExplorer.status.loading'),
                                selection: { id: 'file-explorer-select-all', action: FILE_EXPLORER_ACTION_SELECT_ALL, label: i18n.t('fileExplorer.aria.selectAll') }
                            }).html
                        }

	                    ${renderFileBrowserStatusBar({ idPrefix: 'file-explorer', selection: true }).html}

	                    <input id="file-explorer-upload-files-input" class="u-hidden" type="file" data-action="${FILE_EXPLORER_ACTION_UPLOAD_FILES}" multiple>
	                    <input id="file-explorer-upload-folder-input" class="u-hidden" type="file" data-action="${FILE_EXPLORER_ACTION_UPLOAD_FILES}" multiple directory webkitdirectory>
		            </section>

	            <section id="file-explorer-task-panel" class="file-explorer-card file-explorer-task-panel is-collapsed" hidden data-presence data-presence-atomic>
                    <button id="file-explorer-task-toggle" type="button" class="file-explorer-task-summary"
                        data-action="${FILE_EXPLORER_ACTION_TASK_PANEL_TOGGLE}" aria-expanded="false" aria-controls="file-explorer-task-details" ${renderLabelAttributes(i18n.t('fileExplorer.labels.tasks'))}>
                        <div class="file-explorer-task-summary-head">
                            <div class="u-flex u-flex-col u-gap-2 u-min-w-0 u-flex-auto">
	                            <div class="file-explorer-task-line"><span class="file-explorer-label">${i18n.t('fileExplorer.labels.tasks')}</span><span id="file-explorer-task-count">0</span></div>
	                            <div class="file-explorer-task-line"><span class="file-explorer-label">${i18n.t('fileExplorer.labels.latestTask')}</span><span id="file-explorer-task-label">${i18n.t('fileExplorer.labels.none')}</span></div>
                            </div>
                            <span class="file-explorer-task-toggle-indicator" aria-hidden="true"></span>
                        </div>
                        <div class="file-explorer-task-summary-progress-row">
                            <div id="file-explorer-task-progress-summary" class="file-explorer-task-summary-progress progress-bar"
                                role="progressbar" aria-label="${i18n.t('fileExplorer.labels.tasks')}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0">
                                <span id="file-explorer-task-progress-fill" class="file-explorer-task-summary-progress-fill progress-fill"></span>
                            </div>
                            <span id="file-explorer-task-progress-value" class="file-explorer-task-progress-value">0%</span>
                        </div>
                    </button>
                    <div id="file-explorer-task-details" class="file-explorer-task-details" hidden data-presence data-presence-atomic>
	                    <div class="file-explorer-task-line"><span class="file-explorer-label">${i18n.t('fileExplorer.labels.task_id')}</span><code id="file-explorer-task-id" class="file-explorer-task-id">-</code></div>
                        <div id="file-explorer-task-progress" class="file-explorer-task-progress" data-presence></div>
                    </div>
		            </section>
	        </section>

	    `;

    if (!header.html.includes(CONTENT_SLOT_MARKER)) {
        throw new Error('File Explorer standard header is missing the content slot marker');
    }
    return toTrustedUiHtml(header.html.replace(CONTENT_SLOT_MARKER, content));
};

export { renderFileExplorerPageView };
