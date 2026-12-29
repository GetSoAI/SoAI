/* SoAI - Shared UI primitives list table [frontend/assets/ts/core/uiprimitives/listTable.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { uiAttr, uiHtml } from '@core/security/uiHtml.ts';
import { resolveSortableAriaSortValue, type SortDirection } from '@core/ui/tables/sortableTable.ts';

interface ListTableColumn {
    label: string;
    content?: TrustedHtml | undefined;
    className?: string | undefined;
    sortKey?: string | undefined;
    sortAction?: string | undefined;
    active?: boolean | undefined;
    direction?: SortDirection | 'none' | undefined;
}

interface ListTableOptions {
    tableClassName: string;
    bodyId: string;
    columns: readonly ListTableColumn[];
}

interface SortableTableHeaderOptions {
    className?: string | undefined;
    active?: boolean | undefined;
    action: string;
    column: string;
    direction?: SortDirection | 'none' | undefined;
    label: string;
    labelAttributes?: TrustedHtml | undefined;
    content?: TrustedHtml | undefined;
}

const renderSortableTableHeader = (options: SortableTableHeaderOptions): TrustedHtml => {
    const className = [options.className, 'sortable', options.active ? 'is-active' : ''].filter(Boolean).join(' ');
    const labelAttributes = options.labelAttributes ?? uiHtml`aria-label="${uiAttr(options.label)}" data-tooltip="${uiAttr(options.label)}"`;
    const content = options.content ?? uiHtml`${options.label} `;
    return uiHtml`<th class="${uiAttr(className)}" data-action="${uiAttr(options.action)}" data-sort="${uiAttr(options.column)}" tabindex="0" role="columnheader" aria-sort="${resolveSortableAriaSortValue(options.direction ?? 'none')}" ${labelAttributes}>${content}<span class="sort-indicator"></span></th>`;
};

const renderCollectionListFact = (key: string, label: string, value: string, action: string | null = null, valueMarkup?: TrustedHtml): string => {
    const content = uiHtml`<span class="ui-metric-label">${label}</span><span dir="auto" class="ui-metric-value">${valueMarkup ?? value}</span>`;
    if (action === null) return uiHtml`<span class="ui-collection-list__fact" data-metric-key="${uiAttr(key)}">${content}</span>`.html;
    return uiHtml`<button type="button" class="ui-collection-list__fact ui-collection-list__fact--action" data-action="${uiAttr(action)}" data-metric-key="${uiAttr(key)}" ${renderLabelAttributes({ ariaLabel: `${label} ${value}`.trim(), tooltip: label })}>${content}</button>`.html;
};

const renderCollectionListStatus = (label: string, statusClass: string): string => uiHtml`<span class="ui-collection-list__status ${uiAttr(statusClass)}"><span class="status-led status-led-sm status-led-no-margin" aria-hidden="true"></span><span>${label}</span></span>`.html;

const renderListTableHeader = (column: ListTableColumn): string => {
    const classNames = ['ui-collection-list__header-cell'];
    if (column.className) {
        classNames.push(column.className);
    }
    const labelMarkup = column.content ?? uiHtml`<span class="ui-collection-list__header-label">${column.label}</span>`;
    if (!column.sortKey || !column.sortAction) {
        return `<th class="${uiAttr(classNames.join(' ')).html}" ${renderLabelAttributes(column.label)}>${labelMarkup.html}</th>`;
    }
    return renderSortableTableHeader({ className: classNames.join(' '), action: column.sortAction, column: column.sortKey, direction: column.direction, active: column.active, label: column.label, labelAttributes: renderLabelAttributes(column.label), content: labelMarkup }).html;
};

const renderListTable = (options: ListTableOptions): string => {
    const headers = options.columns.map((column) => renderListTableHeader(column)).join('');
    return `<table class="${uiAttr(options.tableClassName).html} ui-collection-list__table"><thead><tr>${headers}</tr></thead><tbody id="${uiAttr(options.bodyId).html}"></tbody></table>`;
};

export { renderCollectionListFact, renderCollectionListStatus, renderListTable, renderSortableTableHeader };
export type { ListTableColumn, ListTableOptions };
