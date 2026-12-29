/* SoAI - Hardware page process table rendering [frontend/assets/ts/pages/hardware/widgets/processes/processTableRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { prepareEnterWithPresence, removeWithPresence } from '@core/animations/presence/public.ts';
import { resolveCheckerboardClass } from '@core/dom/checkerboardAssignment.ts';
import { dom } from '@core/dom/dom.ts';
import { getDocument } from '@core/environment/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { updateSortableTableIndicators, type SortableHeaderRef } from '@core/ui/tables/sortableTable.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { WindowedTableRows } from '@core/ui/tables/windowedTableRows.ts';
import { formatProcessCpu, formatProcessMemory, formatProcessRuntime } from '@features/hardware/public.ts';
import { normalizeProcessRecord, resolveProcessDisplayName } from '@pages/hardware/widgets/processes/mappers.ts';
import type { ProcessSortColumn, ProcessTableManagerDependencies, SortDirection } from '@pages/hardware/widgets/processes/types.ts';

type ProcessRowRefs = {
    row: HTMLTableRowElement;
    nameCell: HTMLTableCellElement;
    nameSpan: HTMLSpanElement;
    killButton: HTMLButtonElement | null;
    ownerSpan: HTMLSpanElement | null;
    pidValue: HTMLElement;
    cpuValue: HTMLElement;
    memoryValue: HTMLElement;
    runtimeValue: HTMLElement;
};

type ProcessTableElements = {
    table: HTMLTableElement;
    tbody: HTMLTableSectionElement;
    summary: HTMLElement;
    headers: readonly SortableHeaderRef[];
};

type ProcessRowRecord = ReturnType<typeof normalizeProcessRecord>;

const PROCESS_TABLE_COLUMN_COUNT = 5;
const PROCESS_ROW_PID_ATTRIBUTE = 'data-process-pid';
const PROCESS_ROW_SELECTOR = `:scope > tr[${PROCESS_ROW_PID_ATTRIBUTE}]`;
const PROCESS_TABLE_SCROLLER_SELECTOR = '.hardware-process-table-wrapper';
const PROCESS_LOADING_CLASS = 'hardware-process-body-loading';

const ensureKillButton = (documentRef: Document, refs: ProcessRowRefs, pid: number): HTMLButtonElement => {
    if (refs.killButton) {
        return refs.killButton;
    }
    const button = documentRef.createElement('button');
    button.type = 'button';
    button.className = 'process-close-btn';
    button.setAttribute('data-action', 'hardware.process.kill');
    button.setAttribute('data-pid', String(pid));
    const killIcon = documentRef.createElement('span');
    killIcon.setAttribute('aria-hidden', 'true');
    killIcon.textContent = '×';
    button.appendChild(killIcon);
    refs.nameCell.appendChild(button);
    refs.killButton = button;
    return button;
};

const createRowRefs = (documentRef: Document, pid: number, allowKillButtons: boolean): ProcessRowRefs => {
    const row = documentRef.createElement('tr');
    row.setAttribute(PROCESS_ROW_PID_ATTRIBUTE, String(pid));
    const nameCell = documentRef.createElement('td');
    const nameSpan = documentRef.createElement('span');
    nameSpan.className = 'process-name';
    nameSpan.dir = 'auto';
    nameCell.appendChild(nameSpan);

    const pidCell = documentRef.createElement('td');
    const cpuCell = documentRef.createElement('td');
    const memoryCell = documentRef.createElement('td');
    const runtimeCell = documentRef.createElement('td');
    const pidValue = documentRef.createElement('bdi');
    const cpuValue = documentRef.createElement('bdi');
    const memoryValue = documentRef.createElement('bdi');
    const runtimeValue = documentRef.createElement('bdi');
    pidValue.dir = 'ltr';
    cpuValue.dir = 'ltr';
    memoryValue.dir = 'ltr';
    runtimeValue.dir = 'auto';
    pidCell.appendChild(pidValue);
    cpuCell.appendChild(cpuValue);
    memoryCell.appendChild(memoryValue);
    runtimeCell.appendChild(runtimeValue);

    row.appendChild(nameCell);
    row.appendChild(pidCell);
    row.appendChild(cpuCell);
    row.appendChild(memoryCell);
    row.appendChild(runtimeCell);

    const refs: ProcessRowRefs = {
        row,
        nameCell,
        nameSpan,
        killButton: null,
        ownerSpan: null,
        pidValue,
        cpuValue,
        memoryValue,
        runtimeValue
    };

    if (allowKillButtons && pid > 0) {
        refs.killButton = ensureKillButton(documentRef, refs, pid);
    }

    return refs;
};

const updateRowRefs = (documentRef: Document, refs: ProcessRowRefs, processRow: ReturnType<typeof normalizeProcessRecord>, index: number, allowKillButtons: boolean): void => {
    const displayName = resolveProcessDisplayName(processRow);
    if (refs.nameSpan.textContent !== displayName) {
        refs.nameSpan.textContent = displayName;
    }
    setTooltipText(refs.nameSpan, displayName);
    if (allowKillButtons && processRow.pid > 0) {
        const button = ensureKillButton(documentRef, refs, processRow.pid);
        const killLabel = i18n.t('hardware.processes.actions.killTooltip', { name: displayName, pid: processRow.pid });
        setTooltipText(button, killLabel);
        if (button.getAttribute('aria-label') !== killLabel) {
            button.setAttribute('aria-label', killLabel);
        }
    } else if (refs.killButton) {
        removeWithPresence(refs.killButton);
        refs.killButton = null;
    }

    if (processRow.user) {
        if (!refs.ownerSpan) {
            const owner = documentRef.createElement('span');
            owner.className = 'process-owner u-text-tertiary';
            owner.dir = 'ltr';
            owner.classList.add('u-ltr-inline');
            refs.nameCell.appendChild(owner);
            refs.ownerSpan = owner;
        }
        const ownerText = ` @${processRow.user}`;
        if (refs.ownerSpan.textContent !== ownerText) {
            refs.ownerSpan.textContent = ownerText;
        }
    } else if (refs.ownerSpan) {
        refs.ownerSpan.remove();
        refs.ownerSpan = null;
    }

    const rowClass = resolveCheckerboardClass(index);
    if (refs.row.className !== rowClass) {
        refs.row.className = rowClass;
    }

    const pidText = String(processRow.pid);
    if (refs.pidValue.textContent !== pidText) refs.pidValue.textContent = pidText;
    const cpuText = formatProcessCpu(processRow.cpu);
    if (refs.cpuValue.textContent !== cpuText) refs.cpuValue.textContent = cpuText;
    const memText = formatProcessMemory(processRow.mem);
    if (refs.memoryValue.textContent !== memText) refs.memoryValue.textContent = memText;
    const runtimeText = formatProcessRuntime(processRow.time);
    if (refs.runtimeValue.textContent !== runtimeText) refs.runtimeValue.textContent = runtimeText;
};

const updateSortIndicators = (dependencies: ProcessTableManagerDependencies, elements: ProcessTableElements, sortColumn: ProcessSortColumn, sortDirection: SortDirection, lastSortIndicator: { column: ProcessSortColumn; direction: SortDirection } | null): { column: ProcessSortColumn; direction: SortDirection } | null => {
    const last = lastSortIndicator;
    if (last && last.column === sortColumn && last.direction === sortDirection && elements.table.isConnected) {
        return lastSortIndicator;
    }
    const nextLast = { column: sortColumn, direction: sortDirection };
    updateSortableTableIndicators({
        headers: elements.headers,
        activeColumn: sortColumn,
        activeDirection: sortDirection,
        host: dependencies
    });
    return nextLast;
};

const syncProcessRows = (tbody: HTMLTableSectionElement, rows: readonly HTMLTableRowElement[]): void => {
    rows.forEach((row, index) => {
        if (tbody.children[index] !== row) {
            tbody.insertBefore(row, tbody.children[index] ?? null);
        }
    });
    while (tbody.children.length > rows.length) {
        tbody.lastElementChild?.remove();
    }
};

const revealProcessRows = (elements: ProcessTableElements, sync: () => void): void => {
    const listsProcesses = (): boolean => dom.resolve(PROCESS_ROW_SELECTOR, elements.tbody) !== null;
    const listedProcesses = listsProcesses();
    const loading = elements.tbody.classList.contains(PROCESS_LOADING_CLASS);
    elements.tbody.classList.remove(PROCESS_LOADING_CLASS);
    sync();
    if (loading) prepareEnterWithPresence(elements.table, true, true)();
    else if (listedProcesses !== listsProcesses()) prepareEnterWithPresence(elements.tbody, true, true)();
};

const renderEmptyState = (options: { dependencies: ProcessTableManagerDependencies; elements: ProcessTableElements; dataReady: boolean; rowsByPid: Map<number, ProcessRowRefs>; emptyRow: HTMLTableRowElement | null; sortColumn: ProcessSortColumn; sortDirection: SortDirection; lastSortIndicator: { column: ProcessSortColumn; direction: SortDirection } | null }): { emptyRow: HTMLTableRowElement; lastSortIndicator: { column: ProcessSortColumn; direction: SortDirection } | null } => {
    const stateText = options.dataReady ? i18n.t('hardware.processes.noActive') : i18n.t('hardware.processes.awaiting');
    const documentRef = getDocument();
    const row = options.emptyRow ?? documentRef.createElement('tr');
    row.className = '';
    let cell: HTMLTableCellElement | null = row.firstElementChild instanceof HTMLTableCellElement ? row.firstElementChild : null;
    if (!(cell instanceof HTMLTableCellElement)) {
        row.textContent = '';
        cell = documentRef.createElement('td');
        row.appendChild(cell);
    }
    cell.colSpan = 5;
    cell.className = 'u-text-center u-text-tertiary';
    if (cell.textContent !== stateText) {
        cell.textContent = stateText;
    }
    revealProcessRows(options.elements, () => syncProcessRows(options.elements.tbody, [row]));
    options.dependencies.updateText(options.elements.summary, options.dataReady ? i18n.t('hardware.processes.noneDetected') : i18n.t('hardware.processes.connecting'));
    for (const { row } of options.rowsByPid.values()) {
        row.remove();
    }
    options.rowsByPid.clear();
    const nextLast = updateSortIndicators(options.dependencies, options.elements, options.sortColumn, options.sortDirection, options.lastSortIndicator);
    return { emptyRow: row, lastSortIndicator: nextLast };
};

const renderProcessLoadingState = (options: { dependencies: ProcessTableManagerDependencies; elements: ProcessTableElements; rowsByPid: Map<number, ProcessRowRefs>; emptyRow: HTMLTableRowElement | null; sortColumn: ProcessSortColumn; sortDirection: SortDirection; lastSortIndicator: { column: ProcessSortColumn; direction: SortDirection } | null }): { emptyRow: HTMLTableRowElement; lastSortIndicator: { column: ProcessSortColumn; direction: SortDirection } | null } => {
    const documentRef = getDocument();
    const row = options.emptyRow ?? documentRef.createElement('tr');
    options.elements.tbody.classList.add(PROCESS_LOADING_CLASS);
    row.className = 'hardware-process-loading-row';
    let cell: HTMLTableCellElement | null = row.firstElementChild instanceof HTMLTableCellElement ? row.firstElementChild : null;
    if (!(cell instanceof HTMLTableCellElement)) {
        row.textContent = '';
        cell = documentRef.createElement('td');
        row.appendChild(cell);
    }
    cell.colSpan = 5;
    cell.className = 'hardware-process-loading-cell';
    if (!(cell.firstElementChild instanceof HTMLSpanElement)) {
        cell.textContent = '';
        const spinner = documentRef.createElement('span');
        spinner.className = 'loading-spinner hardware-process-loading-spinner';
        spinner.setAttribute('aria-hidden', 'true');
        cell.appendChild(spinner);
    }
    syncProcessRows(options.elements.tbody, [row]);
    options.dependencies.updateText(options.elements.summary, i18n.t('hardware.processes.connecting'));
    for (const { row } of options.rowsByPid.values()) {
        row.remove();
    }
    options.rowsByPid.clear();
    const nextLast = updateSortIndicators(options.dependencies, options.elements, options.sortColumn, options.sortDirection, options.lastSortIndicator);
    return { emptyRow: row, lastSortIndicator: nextLast };
};

const resolveProcessRowKey = (row: HTMLElement): string | null => row.getAttribute(PROCESS_ROW_PID_ATTRIBUTE);

const createProcessRowWindow = (elements: ProcessTableElements): WindowedTableRows<ProcessRowRecord> | null => {
    const scroller = elements.tbody.closest(PROCESS_TABLE_SCROLLER_SELECTOR);
    if (!(scroller instanceof HTMLElement)) return null;
    return new WindowedTableRows<ProcessRowRecord>({
        table: elements.table,
        tbody: elements.tbody,
        scroller,
        columnCount: PROCESS_TABLE_COLUMN_COUNT,
        resolveKey: (processRow) => String(processRow.pid),
        resolveHeightGroup: (processRow) => String(resolveProcessDisplayName(processRow).length + (processRow.user?.length ?? 0))
    });
};

const renderProcessTable = (options: { dependencies: ProcessTableManagerDependencies; elements: ProcessTableElements; dataReady: boolean; processes: readonly ReturnType<typeof normalizeProcessRecord>[]; topProcess: ReturnType<typeof normalizeProcessRecord> | null; allowKillButtons: boolean; rowsByPid: Map<number, ProcessRowRefs>; rowWindow: WindowedTableRows<ProcessRowRecord> | null; emptyRow: HTMLTableRowElement | null; sortColumn: ProcessSortColumn; sortDirection: SortDirection; lastSortIndicator: { column: ProcessSortColumn; direction: SortDirection } | null }): { emptyRow: HTMLTableRowElement | null; lastSortIndicator: { column: ProcessSortColumn; direction: SortDirection } | null } => {
    if (!options.processes.length) {
        options.rowWindow?.release();
        return renderEmptyState({
            dependencies: options.dependencies,
            elements: options.elements,
            dataReady: options.dataReady,
            rowsByPid: options.rowsByPid,
            emptyRow: options.emptyRow,
            sortColumn: options.sortColumn,
            sortDirection: options.sortDirection,
            lastSortIndicator: options.lastSortIndicator
        });
    }

    const documentRef = getDocument();
    const alive = new Set(options.processes.map((processRow) => processRow.pid));

    const renderRow = (processRow: ProcessRowRecord, index: number): HTMLTableRowElement => {
        const refs = options.rowsByPid.get(processRow.pid) ?? createRowRefs(documentRef, processRow.pid, options.allowKillButtons);
        options.rowsByPid.set(processRow.pid, refs);
        updateRowRefs(documentRef, refs, processRow, index, options.allowKillButtons);
        return refs.row;
    };

    revealProcessRows(options.elements, () => {
        if (options.rowWindow === null) syncProcessRows(options.elements.tbody, options.processes.map(renderRow));
        else options.rowWindow.sync(options.processes, renderRow);
    });

    for (const [pid, refs] of options.rowsByPid.entries()) {
        if (!alive.has(pid)) {
            refs.row.remove();
            options.rowsByPid.delete(pid);
        }
    }

    const summaryData = options.topProcess
        ? i18n.t('hardware.processes.summary.topCpu', {
              count: options.processes.length,
              name: resolveProcessDisplayName(options.topProcess),
              cpu: formatProcessCpu(options.topProcess.cpu)
          })
        : i18n.t('hardware.processes.summary.noTopCpu', { count: options.processes.length });
    options.dependencies.updateText(options.elements.summary, summaryData);
    const nextLast = updateSortIndicators(options.dependencies, options.elements, options.sortColumn, options.sortDirection, options.lastSortIndicator);
    return { emptyRow: options.emptyRow, lastSortIndicator: nextLast };
};

export { PROCESS_ROW_SELECTOR, createProcessRowWindow, renderProcessLoadingState, renderProcessTable, resolveProcessRowKey };
export type { ProcessRowRecord, ProcessRowRefs, ProcessTableElements };
