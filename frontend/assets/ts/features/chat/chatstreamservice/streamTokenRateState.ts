/* SoAI - Request token throughput presentation state [frontend/assets/ts/features/chat/chatstreamservice/streamTokenRateState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ChatTokenRateSnapshot } from '@core/api/contracts/chatTokenRateContracts.ts';
import type { ChatStreamTokenRateEnvelope } from '@core/realtime/eventcontracts/chatStreamTokenRate.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { monotonicMs } from '@core/time/clock.ts';
import type { ChatStreamSession } from '@features/chat/chatstreamservice/types.ts';
import type { StreamRuntime } from '@features/chat/chatstreamservice/contracts.ts';
import type { StreamRequestDispositionRegistry } from '@features/chat/chatstreamservice/streamRequestDispositionRegistry.ts';

interface TokenRateRecovery {
    pending: Promise<boolean> | null;
    nextAllowedAtMs: number;
}

const applySessionTokenRate = (session: ChatStreamSession, snapshot: ChatTokenRateSnapshot | undefined, authoritative: boolean = false): boolean => {
    if (!session.active || session.status !== 'streaming' || snapshot === undefined) return false;
    const previous = session.tokenRate;
    if (previous?.measurementId !== snapshot.measurementId && !authoritative) return false;
    if (previous?.measurementId === snapshot.measurementId && snapshot.rateRevision <= previous.rateRevision) return false;
    session.tokenRate = snapshot;
    session.tokenRateReceivedAtMs = monotonicMs();
    return true;
};

const dispatchChatStreamTokenRate = (inputArguments: { envelope: ChatStreamTokenRateEnvelope; sessions: Map<string, ChatStreamSession>; runtime: StreamRuntime; requestDispositions: StreamRequestDispositionRegistry; recovery: TokenRateRecovery; sync: () => Promise<boolean> }): void => {
    const { envelope, sessions, runtime, requestDispositions, recovery } = inputArguments;
    const session = sessions.get(envelope.convId);
    if (!session || !session.active || session.status !== 'streaming' || session.requestId !== envelope.requestId || session.assistantTimestamp !== envelope.assistantAtMs || session.assistantTurnTimestamp !== envelope.assistantTurnAtMs || session.modelVariantIndex !== envelope.modelVariantIndex) return;
    const suppressed = session.transportMode === 'follower' ? requestDispositions.shouldIgnorePassiveStreamEvent(envelope.convId, session.requestId) : requestDispositions.isRequestSuppressed(envelope.convId, session.requestId);
    if (suppressed) return;
    if (session.tokenRate?.measurementId !== envelope.tokenRate.measurementId) {
        if (recovery.pending !== null || monotonicMs() < recovery.nextAllowedAtMs) return;
        recovery.nextAllowedAtMs = monotonicMs() + 5000;
        const pending = inputArguments.sync();
        recovery.pending = pending;
        terminateHandledPromise(
            pending.finally(() => {
                if (recovery.pending === pending) recovery.pending = null;
            })
        );
        return;
    }
    if (applySessionTokenRate(session, envelope.tokenRate)) runtime.notify(session, { type: 'token-rate' });
};

const invalidateSessionTokenRates = (sessions: Map<string, ChatStreamSession>, runtime: StreamRuntime): void => {
    for (const session of sessions.values()) {
        session.tokenRate = undefined;
        session.tokenRateReceivedAtMs = undefined;
        if (session.active && session.status === 'streaming') runtime.notify(session, { type: 'token-rate' });
    }
};

export { applySessionTokenRate, dispatchChatStreamTokenRate, invalidateSessionTokenRates };
export type { TokenRateRecovery };
