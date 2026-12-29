/* SoAI - Read-only terminal transcript for shell activities [frontend/assets/ts/features/chat/toolactivity/shellTerminalTranscript.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { FitAddon } from '@xterm/addon-fit';
import { Terminal, type IBuffer } from '@xterm/xterm';
import type { ShellOutputWindow } from '@core/api/contracts/shellOutputContracts.ts';
import { ElementResizeRedrawWatcher } from '@core/layout/elementResizeRedraw.ts';
import { buildTerminalTheme } from '@core/terminal/terminalTheme.ts';
import { setClipboardTextProvider } from '@core/ui/notifications/clipboardCopy.ts';

const VISIBLE_ROWS = 8;
const TERMINAL_RESET = String.fromCharCode(27) + 'c';
const INACTIVE_OSC_CODES = [0, 1, 2, 4, 8, 10, 11, 12, 52, 104, 110, 111, 112];
const NON_REFLOWABLE_CONTROL = new RegExp(`${String.fromCharCode(27)}(?!\\[[\\d:;]*m)|\\r(?!\\n)|[\\b\\t\\u0080-\\u009f]`, 'u');

const visibleTranscript = (output: string): string => output.replace(/(?:\r?\n)+$/u, '');

const shellTranscriptCanReflow = (output: string): boolean => !NON_REFLOWABLE_CONTROL.test(output);

const readShellTerminalText = (buffer: IBuffer, columns: number): string => {
    const lines: string[] = [];
    let line = buffer.getLine(0);
    for (let index = 0; index < buffer.length && line !== undefined; index += 1) {
        const next = buffer.getLine(index + 1);
        const wrapped = next?.isWrapped === true;
        const lastCell = wrapped ? line.getCell(columns - 1) : undefined;
        const wrapPadding = lastCell?.getChars() === '' && lastCell.getWidth() === 1 && next?.getCell(0)?.getWidth() === 2;
        const text = line.translateToString(!wrapped, 0, wrapPadding ? columns - 1 : columns);
        if (line.isWrapped && lines.length > 0) lines[lines.length - 1] += text;
        else lines.push(text);
        line = next;
    }
    while (lines.at(-1) === '') lines.pop();
    return lines.join('\n');
};

class ShellTerminalTranscript {
    readonly #terminal: Terminal;
    readonly #fit = new FitAddon();
    readonly #lifetime = new AbortController();
    readonly #element: HTMLElement;
    readonly #resize = new ElementResizeRedrawWatcher();
    #slot: HTMLElement;
    #copy: HTMLElement | null = null;
    #sourceId = '';
    #output = '';
    #queuedWrites = 0;
    #disposed = false;
    #fitting = false;

    constructor(slot: HTMLElement, window: ShellOutputWindow, onScroll: (atBottom: boolean) => void) {
        const view = slot.ownerDocument.defaultView;
        if (view === null) throw new Error('Shell transcript requires an owning window.');
        this.#slot = slot;
        this.#element = slot.ownerDocument.createElement('div');
        this.#element.className = 'inline-tool-shell-viewport';
        const style = view.getComputedStyle(slot);
        this.#terminal = new Terminal({
            disableStdin: true,
            convertEol: true,
            cursorInactiveStyle: 'none',
            screenReaderMode: true,
            rows: 1,
            scrollback: window.maxChars + window.maxLines,
            fontFamily: style.fontFamily,
            fontSize: Number.parseFloat(style.fontSize),
            lineHeight: 1,
            theme: buildTerminalTheme()
        });
        try {
            for (const code of INACTIVE_OSC_CODES) this.#terminal.parser.registerOscHandler(code, () => true);
            this.#terminal.loadAddon(this.#fit);
            slot.append(this.#element);
            this.#terminal.open(this.#element);
            this.#terminal.onScroll(() => {
                if (this.#disposed || this.#fitting || this.#queuedWrites > 0 || !this.#element.isConnected) return;
                const buffer = this.#terminal.buffer.active;
                onScroll(buffer.viewportY === buffer.baseY);
            });
            this.#resize.observe(this.#element, this.#fitViewport);
            view.addEventListener(
                'themeChanged',
                () => {
                    this.#terminal.options.theme = buildTerminalTheme();
                },
                { signal: this.#lifetime.signal }
            );
            this.#fitViewport();
        } catch (error) {
            this.#release();
            throw error;
        }
    }

    readonly #readClipboardText = (): string => readShellTerminalText(this.#terminal.buffer.active, this.#terminal.cols);

    readonly #fitViewport = (): void => {
        if (this.#disposed || !this.#element.isConnected || this.#element.clientWidth === 0 || this.#queuedWrites > 0 || this.#slot.closest('.inline-activity[data-collapsed="true"]')) return;
        this.#fitting = true;
        try {
            const columns = this.#fit.proposeDimensions()?.cols;
            if (columns !== undefined && columns !== this.#terminal.cols) this.#terminal.resize(columns, this.#terminal.rows);
            const buffer = this.#terminal.buffer.active;
            let row = buffer.length - 1;
            while (row >= 0 && !buffer.getLine(row)?.translateToString(true)) row -= 1;
            const rows = Math.max(1, Math.min(row + 1, VISIBLE_ROWS));
            if (rows !== this.#terminal.rows) this.#terminal.resize(this.#terminal.cols, rows);
        } finally {
            this.#fitting = false;
        }
    };

    update(slot: HTMLElement, copy: HTMLElement | null, window: ShellOutputWindow): void {
        if (this.#slot !== slot || this.#element.parentElement !== slot) slot.append(this.#element);
        this.#slot = slot;
        if (copy !== this.#copy) {
            if (this.#copy !== null) setClipboardTextProvider(this.#copy, null);
            if (copy !== null) setClipboardTextProvider(copy, this.#readClipboardText);
            this.#copy = copy;
        }
        const output = visibleTranscript(window.output);
        const append = window.sourceId === this.#sourceId && output.startsWith(this.#output);
        const chunk = append ? output.slice(this.#output.length) : TERMINAL_RESET + output;
        this.#output = output;
        this.#sourceId = window.sourceId;
        if (chunk.length !== 0) {
            this.#queuedWrites += 1;
            this.#terminal.write(chunk, () => {
                if (this.#disposed) return;
                this.#queuedWrites -= 1;
                if (this.#queuedWrites === 0) this.#fitViewport();
            });
        }
    }

    dispose(): void {
        this.#release();
    }

    #release(): void {
        this.#disposed = true;
        if (this.#copy !== null) setClipboardTextProvider(this.#copy, null);
        this.#resize.disconnect();
        this.#lifetime.abort();
        this.#terminal.dispose();
        this.#element.remove();
        this.#slot.hidden = true;
    }
}

export { ShellTerminalTranscript, readShellTerminalText, shellTranscriptCanReflow };
