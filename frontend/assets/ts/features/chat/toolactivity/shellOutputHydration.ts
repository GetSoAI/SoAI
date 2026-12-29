/* SoAI - Owned shell activity output hydration [frontend/assets/ts/features/chat/toolactivity/shellOutputHydration.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeShellOutputWindow, serializeShellOutputWindow, type ShellOutputWindow, type ShellOutputWindowRequest } from '@core/api/contracts/shellOutputContracts.ts';
import { decodeToolCallSnapshotForRequest, serializeToolCallSnapshotRequest, type ToolCallSnapshotRequest } from '@core/api/contracts/chatRealtimeSnapshotContracts.ts';
import { mergeShellOutputWindows } from '@core/chat/shellOutputWindow.ts';
import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import { dom } from '@core/dom/dom.ts';
import { createAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { stableJsonStringify } from '@core/serialization/json.ts';
import { createThrottledHandler } from '@core/timers/scheduledHandlers.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { requestWebSocketSnapshotPayload } from '@core/websocketclient/snapshotPayload.ts';
import { toolUsesShellOutputWindow } from '@features/chat/toolactivity/toolLiveResultPolicy.ts';
import { captureShellOutputScrollAnchor, restoreShellOutputScrollAnchor, type ShellOutputScrollAnchor } from '@features/chat/toolactivity/shellOutputScroll.ts';
import { ShellTerminalTranscript, shellTranscriptCanReflow } from '@features/chat/toolactivity/shellTerminalTranscript.ts';

type ShellOutputDirection = 'older' | 'newer';

interface ShellOutputView {
    identity: ToolCallSnapshotRequest;
    window: ShellOutputWindow | null;
    snapshot: JsonObject | null;
    rendered: ShellOutputWindow | null;
    followTail: boolean;
    direction: ShellOutputDirection | null;
    pre: HTMLElement | null;
    terminal: ShellTerminalTranscript | null;
    terminalFailed: boolean;
    release: (() => void) | null;
    deferredForget: (() => HTMLElement | null) | null;
    anchor: ShellOutputScrollAnchor | null;
    inFlight: { signal: AbortSignal; result: Promise<JsonValue> } | null;
}

const viewKey = (identity: ToolCallSnapshotRequest): string => stableJsonStringify([identity.conversationId, identity.assistantTurnAtMs, identity.modelVariantIndex, identity.callId]);

class ShellOutputHydration {
    readonly #views = new Map<string, ShellOutputView>();
    readonly #generation = new SequenceToken();

    dispose(): void {
        this.#generation.invalidate();
        for (const key of this.#views.keys()) this.forget(key);
    }

    forgetConversation(conversationId: string): void {
        for (const [key, view] of this.#views) {
            if (view.identity.conversationId !== conversationId) continue;
            this.forget(key);
        }
    }

    forget(key: string): HTMLElement | null {
        const view = this.#views.get(key);
        if (view === undefined) return null;
        view.release?.();
        view.terminal?.dispose();
        if (view.pre !== null) view.pre.hidden = false;
        this.#views.delete(key);
        const activity = view.pre?.closest('.inline-activity-type-tool');
        return view.window !== null && activity instanceof HTMLElement ? activity : null;
    }

    deferForget(key: string): (() => HTMLElement | null) | null {
        const view = this.#views.get(key);
        if (view === undefined || view.window === null) return null;
        const forget = (): HTMLElement | null => (this.#views.get(key) === view && view.deferredForget === forget ? this.forget(key) : null);
        view.deferredForget = forget;
        return forget;
    }

    async load(identity: ToolCallSnapshotRequest, signal: AbortSignal, key = viewKey(identity)): Promise<JsonValue> {
        if (signal.aborted) throw createAbortError('Shell output request was cancelled.');
        for (const [ownedKey, ownedView] of this.#views) if (ownedView.pre !== null && !ownedView.pre.isConnected) this.forget(ownedKey);
        let view = this.#views.get(key);
        if (view !== undefined && viewKey(view.identity) !== viewKey(identity)) {
            this.forget(key);
            view = undefined;
        }
        if (view === undefined) {
            view = { identity, window: null, snapshot: null, rendered: null, followTail: true, direction: null, pre: null, terminal: null, terminalFailed: false, release: null, deferredForget: null, anchor: null, inFlight: null };
            this.#views.set(key, view);
        }
        view.deferredForget = null;
        if (!view.followTail && view.direction === null && view.snapshot !== null) return view.snapshot;
        if (view.inFlight !== null && !view.inFlight.signal.aborted) return view.inFlight.result;
        const ownedView = view;
        const pending = { signal, result: this.#loadWindows(ownedView, key, identity, signal) };
        ownedView.inFlight = pending;
        return pending.result.finally(() => {
            if (ownedView.inFlight === pending) ownedView.inFlight = null;
        });
    }

    hasWindow(key: string): boolean {
        return this.#views.get(key)?.window != null;
    }

    async #loadWindows(view: ShellOutputView, key: string, identity: ToolCallSnapshotRequest, signal: AbortSignal): Promise<JsonValue> {
        let snapshot: JsonValue;
        do {
            if (signal.aborted || this.#views.get(key) !== view) throw createAbortError('Shell output view was released.');
            snapshot = await this.#loadWindow(view, key, identity, signal);
        } while (view.direction !== null);
        return snapshot;
    }

    async #loadWindow(view: ShellOutputView, key: string, identity: ToolCallSnapshotRequest, signal: AbortSignal): Promise<JsonValue> {
        const generation = this.#generation.value;
        const followedTail = view.followTail;
        const direction = view.direction ?? 'newer';
        view.direction = null;
        const previous = view.window;
        let outputWindow: ShellOutputWindowRequest = {};
        if (previous !== null) {
            const overlap = Math.max(1, Math.floor((previous.endChars - previous.startChars) / 4));
            outputWindow = direction === 'older' ? { sourceId: previous.sourceId, beforeChars: Math.min(previous.endChars, previous.startChars + overlap) } : { sourceId: previous.sourceId, afterChars: view.followTail ? previous.endChars : Math.max(previous.startChars, previous.endChars - overlap) };
        }
        const response = await requestWebSocketSnapshotPayload('webui.chat.tool_calls.by_call_id', serializeToolCallSnapshotRequest({ ...identity, outputWindow }), { signal });
        if (signal.aborted || !this.#generation.isActive(generation) || this.#views.get(key) !== view) throw createAbortError('Shell output view was released.');
        const snapshot = decodeToolCallSnapshotForRequest(response, identity);
        if (!toolUsesShellOutputWindow(snapshot.toolName) || snapshot.result === null) return snapshot.payload;
        const result = requireRecord(snapshot.result, 'Shell tool result');
        const incoming = decodeShellOutputWindow(result);
        if (result['output'] === undefined && incoming === null) return snapshot.payload;
        if (incoming === null) throw new TypeError('Shell output window response is missing its contract.');
        if (previous !== null && incoming.sourceId === previous.sourceId && incoming.revision < previous.revision && view.snapshot !== null) return view.snapshot;
        const window = followedTail && !view.followTail && view.rendered !== null && incoming.sourceId === view.rendered.sourceId && !incoming.reset ? view.rendered : mergeShellOutputWindows(previous, incoming, direction === 'older' ? 'head' : 'tail');
        view.window = window;
        view.snapshot = { ...snapshot.payload, 'result': { ...result, ...serializeShellOutputWindow(window) } };
        return view.snapshot;
    }

    prepareCommit(key: string): void {
        const view = this.#views.get(key);
        if (view === undefined || view.pre === null || view.pre.hidden || view.rendered === null || view.followTail) return;
        view.anchor = captureShellOutputScrollAnchor(view.pre, view.rendered);
    }

    bindOutputView(root: HTMLElement, key: string, refresh: () => void): void {
        const view = this.#views.get(key);
        if (view === undefined || view.window === null) return;
        const shell = dom.resolve(':scope > .inline-activity-details > .inline-tool-result > .inline-tool-shell', root);
        const pre = dom.resolve('[data-field-key="output"] pre', shell ?? root);
        if (!(pre instanceof HTMLElement)) return;
        if (view.pre !== pre) {
            view.release?.();
            const resources = new ResourceTracker();
            const scroll = createThrottledHandler(
                () => {
                    const window = view.rendered ?? view.window;
                    if (window === null || !root.isConnected || pre.hidden) return;
                    const wasFollowing = view.followTail;
                    const atBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 2;
                    view.followTail = atBottom && !window.hasNewer;
                    if (pre.scrollTop <= 2 && window.hasOlder) view.direction = 'older';
                    else if (atBottom && (window.hasNewer || !wasFollowing)) view.direction = 'newer';
                    else view.direction = null;
                    if (view.direction !== null) refresh();
                },
                250,
                { setTimer: (callback, delay) => resources.setTimeout(callback, delay), clearTimer: (timer) => resources.clearTimeout(timer), nowMs: () => performance.now() }
            );
            const unsubscribe = resources.addEventListener(pre, 'scroll', () => scroll(), { passive: true });
            view.release = () => {
                scroll.cancel();
                unsubscribe();
                resources.clearAllTimers();
                resources.seal();
            };
            view.pre = pre;
        }
        if (!this.#bindTerminalView(view, shell, pre, view.window, refresh)) {
            if (view.followTail) pre.scrollTop = pre.scrollHeight;
            else restoreShellOutputScrollAnchor(pre, view.window, view.anchor);
        }
        view.anchor = null;
        view.rendered = view.window;
    }

    #bindTerminalView(view: ShellOutputView, shell: Element | null, pre: HTMLElement, window: ShellOutputWindow, refresh: () => void): boolean {
        const slot = shell === null ? null : dom.resolve('.inline-tool-shell-emulator', shell);
        if (slot instanceof HTMLElement && window.startChars === 0 && !window.hasNewer && window.output.length > 0 && !view.terminalFailed && shellTranscriptCanReflow(window.output)) {
            slot.hidden = false;
            try {
                view.terminal ??= new ShellTerminalTranscript(slot, window, (atBottom) => {
                    const wasFollowing = view.followTail;
                    view.followTail = atBottom;
                    view.direction = atBottom && !wasFollowing ? 'newer' : null;
                    if (view.direction !== null) refresh();
                });
                const copy = dom.resolve('.inline-tool-shell-copy', shell ?? pre);
                view.terminal.update(slot, copy instanceof HTMLElement ? copy : null, window);
                pre.hidden = true;
                return true;
            } catch (error) {
                view.terminalFailed = true;
                slot.replaceChildren();
                slot.hidden = true;
                errorHandler.warn('ShellOutputHydration', 'Terminal transcript failed to initialize', ensureError(error));
            }
        }
        view.terminal?.dispose();
        view.terminal = null;
        pre.hidden = false;
        return false;
    }
}

export { ShellOutputHydration };
